"""企业批处理适配：先创建挂起的 Job，执行账本落库后才放行 Pod。"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from app.errors import ConfigurationError, ConflictError, IsolationUnavailableError
from app.k8s.cluster_client import ClusterClient
from app.k8s.job_controller import K8sJobController, build_job_manifest
from app.runtime.process import StreamResult
from app.runtime.workspace import repository_root, scratch_root
from app.sandbox.limits import resolve_max_containers
from app.sandbox.models import (ContainerInspection, ContainerRef, ContainerSpec, LogChunk,
                                ResourceSample, StopReport)
from app.sandbox.runtime_adapter import ResolvedImage, RuntimeContainerSpec
from app.sandbox.runtime_gc import RuntimeGC


class ClusterWorkerController:
    confirmed_by = 'kubernetes_job_controller'

    def __init__(self, client: ClusterClient, image: str, claim: str) -> None:
        self.jobs = K8sJobController(client)
        if not re.fullmatch(r'[a-z0-9][a-z0-9./:_-]+@sha256:[a-f0-9]{64}', image) or len(image) > 200:
            raise ConfigurationError('Kubernetes 需要固定摘要的仓库镜像')
        if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,62}', claim):
            raise ConfigurationError('必须指定独立的工作目录 PVC')
        self.client = client
        self.namespace = self.jobs._registry.cluster_config.jobs_namespace
        self.image = image
        self.claim = claim
        self.gc: RuntimeGC | None = None

    def list_managed(self) -> tuple[ContainerRef, ...]:
        return self.jobs.list_managed()

    def resolve_image(self, image: str, *, pull: bool) -> ResolvedImage:
        if image != self.image or pull:
            raise ConfigurationError('未批准的集群镜像')
        return ResolvedImage(reference=image, image_id=image.split('@')[1])

    def manifest(self, spec: ContainerSpec, timeout_s: int) -> dict[str, Any]:
        if not spec.argv or spec.image != self.image or not spec.user or spec.user.startswith('0:'):
            raise ConfigurationError('集群批处理要求非 root Worker 与已批准的命令')
        uid, gid = map(int, spec.user.split(':'))
        if uid <= 0 or gid <= 0 or timeout_s <= 0:
            raise ConfigurationError('非法执行用户或时限')
        runtime = RuntimeContainerSpec(name=spec.container_name(), image_reference=self.image,
                                       argv=spec.argv, workdir=spec.workdir, labels=spec.labels())
        job = build_job_manifest(job_name=runtime.name, namespace=self.namespace, image_reference=self.image,
                                 spec=runtime, cluster_config=self.jobs._registry.cluster_config, labels=runtime.labels)
        job['spec'].update(suspend=True, backoffLimit=0, activeDeadlineSeconds=timeout_s)
        pod = job['spec']['template']['spec']
        pod.update(automountServiceAccountToken=False, enableServiceLinks=False,
                   volumes=[{'name': 'work', 'persistentVolumeClaim': {'claimName': self.claim}},
                            {'name': 'tmp', 'emptyDir': {'medium': 'Memory'}}])
        container = pod['containers'][0]
        container['securityContext'].update(runAsUser=uid, runAsGroup=gid, seccompProfile={'type': 'RuntimeDefault'})
        memory = f'{spec.memory_mib // 1024}Gi' if spec.memory_mib % 1024 == 0 else f'{spec.memory_mib}Mi'
        resources = {'cpu': str(spec.cpus), 'memory': memory}
        container['resources'] = {'limits': resources, 'requests': resources}
        mounts = [{'name': 'tmp', 'mountPath': '/tmp'}]
        root = scratch_root().resolve(strict=True)
        expected = {'/src/design': True, '/src/scratch': False}
        for mount in spec.mounts:
            target = mount.container_path
            source = Path(mount.host_path).resolve(strict=True)
            # 应用与示例来自钉住的镜像，不允许将 Worker 宿主目录传给节点。
            if target in ('/src/app', '/src/examples') and mount.read_only and source == repository_root() / target[5:]:
                continue
            if (expected.pop(target, None) is not mount.read_only or not source.is_relative_to(root)
                    or source == root or not source.is_dir()):
                raise ConfigurationError('非法集群挂载')
            mounts.append({'name': 'work', 'mountPath': target, **({'readOnly': True} if mount.read_only else {}),
                           'subPath': source.relative_to(root).as_posix()})
        if expected or len({m['subPath'].split('/')[0] for m in mounts[1:]}) != 2:
            raise ConfigurationError('输入输出必须是独立工作区')
        container['volumeMounts'] = mounts
        return job

    def create(self, spec: ContainerSpec, *, image: ResolvedImage, timeout_s: int) -> ContainerRef:
        if self.gc is not None:
            self.gc.scan(apply=True)
        if image.reference != self.image or len(self.list_managed()) >= resolve_max_containers():
            raise IsolationUnavailableError('镜像未批准或集群实例容量已满')
        manifest = self.manifest(spec, timeout_s)
        created = self.client.create_job(self.namespace, manifest)
        ref = self.jobs._reference(created, self.namespace)
        if (ref.name != spec.container_name() or not created['spec'].get('suspend')
                or created['spec'].get('activeDeadlineSeconds') != timeout_s):
            raise ConflictError('未确认 Job 挂起状态')
        self.verify_observed(ref, spec)
        return ref

    def _job(self, ref: ContainerRef) -> dict[str, Any]:
        job = self.client.get_job(self.namespace, ref.name)
        if not job or self.jobs._reference(job, self.namespace) != ref or ref.image != self.image:
            raise ConflictError('集群 Job 身份不匹配')
        return job

    def verify_observed(self, ref: ContainerRef, spec: ContainerSpec) -> None:
        self._verify_template(ref, spec, self._job(ref)['spec'])

    def _verify_template(self, ref: ContainerRef, spec: ContainerSpec, job: dict[str, Any]) -> None:
        pod = job['template']['spec']
        expected = self.manifest(spec, job['activeDeadlineSeconds'])['spec']['template']['spec']
        approved = expected['containers'][0]
        container = pod['containers'][0]
        if (job.get('backoffLimit') != 0 or job.get('parallelism', 1) != 1 or job.get('completions', 1) != 1
                or job['template']['metadata']['labels'].get('app.kubernetes.io/managed-by') != 'chipdesign-agent'
                or pod.get('restartPolicy') != 'Never' or pod.get('enableServiceLinks') is not False
                or container.get('image') != self.image or container.get('resources') != approved['resources']
                or len(pod['containers']) != 1 or pod.get('automountServiceAccountToken') is not False
                or pod.get('initContainers') or pod.get('hostNetwork') or pod.get('hostPID') or pod.get('hostIPC')
                or pod.get('volumes') != expected['volumes'] or 'ttlSecondsAfterFinished' in job
                or container.get('volumeMounts') != approved['volumeMounts']
                or container.get('securityContext') != approved['securityContext']
                or container.get('workingDir') != spec.workdir or container.get('envFrom') or container.get('env')
                or any(ref.labels.get(k) != v for k, v in spec.labels().items())
                or container['command'] != list(spec.argv) or container.get('args')):
            raise ConflictError('集群 Job 与批准规格不符')

    def start(self, ref: ContainerRef, *, spec: ContainerSpec, timeout_s: int) -> None:
        # 对即将用于条件 PATCH 的同一版本重新核验，防止挂起期间规格变化。
        job = self._job(ref)
        if not job['spec'].get('suspend') or job['spec'].get('activeDeadlineSeconds') != timeout_s:
            raise ConflictError('Job 已启动或执行期限发生变化')
        self._verify_template(ref, spec, job['spec'])
        self.client.patch_job(self.namespace, ref.name, job['metadata'], {'suspend': False})

    def _resolve(self, ref: ContainerRef | str) -> ContainerRef:
        if isinstance(ref, str):
            matches = [r for r in self.list_managed() if r.container_id == ref]
            if len(matches) != 1:
                raise ConflictError('不能唯一定位执行 Job')
            return matches[0]
        if ref.image == self.image.split('@')[1]:
            return ref.model_copy(update={'image': self.image})
        return ref

    def inspect(self, ref: ContainerRef | str) -> ContainerInspection:
        ref = self._resolve(ref)
        status = self.jobs.inspect(ref)
        return ContainerInspection(name=ref.name, image_id=ref.image.split('@')[1], **status.model_dump())

    def stop(self, ref: ContainerRef, *, grace_s: int = 10) -> StopReport:
        ref = self._resolve(ref)
        # 缩短期限而非删除 Job，保留 Pod 日志供回收门禁核验。
        job = self._job(ref)
        if not job['spec'].get('suspend') and self.jobs.inspect(ref).state != 'exited':
            self.client.patch_job(self.namespace, ref.name, job['metadata'], {'activeDeadlineSeconds': 1})
        for _ in range(grace_s + 1):
            if self.jobs.inspect(ref).state == 'exited':
                return StopReport(container_id=ref.container_id, stopped=True, confirmed_by=self.confirmed_by)
            time.sleep(1)
        return StopReport(container_id=ref.container_id, stopped=False, confirmed_by=self.confirmed_by)

    def sample(self, ref: ContainerRef) -> ResourceSample | None:
        try:
            sample = self.jobs.sample(ref)
        except IsolationUnavailableError:
            return None
        return ResourceSample(**sample.model_dump(), source='kubernetes_metrics') if sample else None

    def capture_logs(self, ref: ContainerRef, *, sink: Path) -> StreamResult:
        self._job(self._resolve(ref))
        pods = self.client.list_pods(self.namespace, label_selector=f'batch.kubernetes.io/controller-uid={ref.container_id}')
        if len(pods) != 1 or not any(o.get('uid') == ref.container_id and o.get('controller')
                                    for o in pods[0]['metadata']['ownerReferences']):
            raise ConflictError('无法确认唯一执行 Pod')
        data = self.client.full_pod_log(self.namespace, pods[0]['metadata']['name'])
        with sink.open('xb') as handle:
            handle.write(data)
        return StreamResult(exit_code=0, timed_out=False, duration_s=0, captured_bytes=len(data),
                            truncated=False, dropped_bytes=0, log_path=str(sink))

    def preview_logs(self, path: Path, *, limit: int = 256 * 1024) -> LogChunk:
        chunk = self.jobs.preview_logs(path, limit=limit)
        return LogChunk(**chunk.model_dump(exclude={'source'}), source='kubernetes_logs')
