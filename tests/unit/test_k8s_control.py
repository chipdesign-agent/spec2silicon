"""K8s Control Layer 单元测试。

覆盖：
- 镜像注册/审核
- 资源配额映射
- 节点池管理
- K8s Job manifest 生成
- K8sRuntimeAdapter Protocol 验证
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.k8s import (
    ImageApprovalStatus,
    K8sClusterConfig,
    K8sControlRegistry,
    K8sResourceRequirements,
    NodePool,
    NodePoolPurpose,
    RegisteredImage,
    ResourceProfileMapping,
)
from app.k8s.job_controller import K8sJobController, build_job_manifest
from app.k8s.runtime_adapter import K8sRuntimeAdapter
from app.sandbox.runtime_adapter import (
    ResolvedImage,
    RuntimeAdapter,
    RuntimeContainerSpec,
    RuntimeMountSpec,
)

# ---------------------------------------------------------------------------
# Image Registry
# ---------------------------------------------------------------------------


class TestRegisteredImage:
    def test_pinned_reference(self) -> None:
        img = RegisteredImage(
            image_id="cda-eda",
            name="CDA EDA",
            repository="registry.example.com/cda-eda",
            tag="6.9",
            digest="sha256:" + "a" * 64,
        )
        assert "@sha256:" in img.pinned_reference
        assert img.display_reference == "registry.example.com/cda-eda:6.9"

    def test_frozen(self) -> None:
        img = RegisteredImage(
            image_id="test", name="Test",
            repository="test", digest="sha256:" + "a" * 64,
        )
        with pytest.raises(ValidationError):
            img.name = "changed"  # type: ignore[misc]


class TestK8sControlRegistry:
    def setup_method(self) -> None:
        self.registry = K8sControlRegistry()

    def _register_test_image(self, image_id="test-img", **kwargs) -> RegisteredImage:
        defaults = dict(
            image_id=image_id, name="Test Image",
            repository="test/img", digest="sha256:" + "a" * 64,
            tools={"verilator": "5.050"},
        )
        defaults.update(kwargs)
        img = RegisteredImage(**defaults)
        self.registry.register_image(img)
        return img

    def test_register_and_get(self) -> None:
        img = self._register_test_image()
        assert self.registry.get_image("test-img") is img

    def test_register_duplicate_rejected(self) -> None:
        self._register_test_image()
        with pytest.raises(ValueError, match="已注册"):
            self._register_test_image()

    def test_approve_image(self) -> None:
        self._register_test_image()
        approved = self.registry.approve_image("test-img", approved_by="admin")
        assert approved.status == ImageApprovalStatus.APPROVED
        assert approved.approved_by == "admin"

    def test_list_images_by_status(self) -> None:
        self._register_test_image("img-1")
        self._register_test_image("img-2")
        self.registry.approve_image("img-1", approved_by="admin")
        approved = self.registry.list_images(status=ImageApprovalStatus.APPROVED)
        assert len(approved) == 1
        pending = self.registry.list_images(status=ImageApprovalStatus.PENDING)
        assert len(pending) == 1

    def test_find_image_by_tool(self) -> None:
        self._register_test_image("img-v", tools={"verilator": "5.050"})
        self.registry.approve_image("img-v", approved_by="admin")
        results = self.registry.find_image_by_tool("verilator")
        assert len(results) == 1

    def test_resource_mapping(self) -> None:
        mapping = self.registry.get_resource_mapping("small")
        assert mapping is not None
        assert mapping.k8s_requirements.cpu_limit == "1"

    def test_custom_resource_mapping(self) -> None:
        custom = ResourceProfileMapping(
            profile_id="custom",
            resource_class="small",
            k8s_requirements=K8sResourceRequirements(
                cpu_request="2", cpu_limit="4",
                memory_request="4Gi", memory_limit="8Gi",
            ),
        )
        self.registry.set_resource_mapping(custom)
        assert self.registry.get_resource_mapping("custom") is custom

    def test_node_pools(self) -> None:
        pools = self.registry.list_node_pools()
        assert len(pools) >= 1
        general = self.registry.get_node_pool("general")
        assert general is not None

    def test_node_pools_by_purpose(self) -> None:
        pools = self.registry.list_node_pools(purpose=NodePoolPurpose.EDA_SIMULATION)
        assert len(pools) >= 1

    def test_security_mapping(self) -> None:
        mapping = self.registry.get_security_mapping("sandbox-strict")
        assert mapping is not None
        assert mapping.security_context.read_only_rootfs is True

    def test_cluster_config(self) -> None:
        config = self.registry.cluster_config
        assert config.jobs_namespace == "chipdesign-jobs"


# ---------------------------------------------------------------------------
# Job Manifest Builder
# ---------------------------------------------------------------------------


class TestBuildJobManifest:
    def test_minimal_manifest(self) -> None:
        spec = RuntimeContainerSpec(
            name="test-job", image_reference="test:latest",
            argv=("echo", "hello"),
        )
        config = K8sClusterConfig()
        manifest = build_job_manifest(
            job_name="test-job", namespace="test-ns",
            image_reference="test:latest", spec=spec,
            cluster_config=config,
        )
        assert manifest["kind"] == "Job"
        assert manifest["metadata"]["name"] == "test-job"
        container = manifest["spec"]["template"]["spec"]["containers"][0]
        assert container["image"] == "test:latest"
        assert container["command"] == ["echo", "hello"]

    def test_security_context(self) -> None:
        spec = RuntimeContainerSpec(
            name="test-job", image_reference="test:latest",
            argv=("echo",),
        )
        config = K8sClusterConfig()
        manifest = build_job_manifest(
            job_name="test-job", namespace="test-ns",
            image_reference="test:latest", spec=spec,
            cluster_config=config,
        )
        sec_ctx = manifest["spec"]["template"]["spec"]["containers"][0]["securityContext"]
        assert sec_ctx["readOnlyRootFilesystem"] is True
        assert sec_ctx["runAsNonRoot"] is True
        assert "ALL" in sec_ctx["capabilities"]["drop"]

    def test_resource_mapping(self) -> None:
        spec = RuntimeContainerSpec(
            name="test-job", image_reference="test:latest",
            argv=("echo",),
        )
        config = K8sClusterConfig()
        mapping = ResourceProfileMapping(
            profile_id="large",
            resource_class="large",
            k8s_requirements=K8sResourceRequirements(
                cpu_request="2", cpu_limit="4",
                memory_request="4Gi", memory_limit="8Gi",
            ),
        )
        manifest = build_job_manifest(
            job_name="test-job", namespace="test-ns",
            image_reference="test:latest", spec=spec,
            resource_mapping=mapping, cluster_config=config,
        )
        resources = manifest["spec"]["template"]["spec"]["containers"][0]["resources"]
        assert resources["limits"]["cpu"] == "4"
        assert resources["limits"]["memory"] == "8Gi"

    def test_node_selector(self) -> None:
        spec = RuntimeContainerSpec(
            name="test-job", image_reference="test:latest",
            argv=("echo",),
        )
        config = K8sClusterConfig()
        pool = NodePool(
            pool_id="eda", name="EDA",
            purpose=NodePoolPurpose.EDA_SIMULATION,
            node_selector={"node-type": "eda"},
        )
        manifest = build_job_manifest(
            job_name="test-job", namespace="test-ns",
            image_reference="test:latest", spec=spec,
            node_pool=pool, cluster_config=config,
        )
        assert manifest["spec"]["template"]["spec"]["nodeSelector"]["node-type"] == "eda"

    def test_mounts(self) -> None:
        spec = RuntimeContainerSpec(
            name="test-job", image_reference="test:latest",
            argv=("echo",),
            mounts=(RuntimeMountSpec(host_path="/src", container_path="/dst", read_only=True),),
        )
        config = K8sClusterConfig()
        manifest = build_job_manifest(
            job_name="test-job", namespace="test-ns",
            image_reference="test:latest", spec=spec,
            cluster_config=config,
        )
        pod_spec = manifest["spec"]["template"]["spec"]
        assert len(pod_spec["volumes"]) == 1
        assert pod_spec["containers"][0]["volumeMounts"][0]["readOnly"] is True


# ---------------------------------------------------------------------------
# K8sRuntimeAdapter
# ---------------------------------------------------------------------------


class FakeK8sClient:
    """K8sClient 替身。"""

    def __init__(self):
        self.jobs = {}
        self.pods = {}

    def create_job(self, namespace, manifest):
        name = manifest["metadata"]["name"]
        manifest["metadata"].update(uid="uid-" + name, resourceVersion="1")
        self.jobs[name] = {**manifest, "status": {"active": 1}}
        self.pods[name] = {"metadata": {"name": f"{name}-pod"}, "status": {"phase": "Running"}}
        return self.jobs[name]

    def list_jobs(self, namespace, *, label_selector):
        return list(self.jobs.values())

    def get_job(self, namespace, name):
        return self.jobs.get(name, {})

    def get_pod_logs(self, namespace, pod_name, *, tail_lines=5000):
        return "test log output"

    def delete_job(self, namespace, name, *, uid, resource_version, grace_period_s=10):
        assert uid == self.jobs[name]["metadata"]["uid"]
        assert resource_version == self.jobs[name]["metadata"]["resourceVersion"]
        self.jobs.pop(name, None)
        self.pods.pop(name, None)

    def get_pod_metrics(self, namespace, pod_name):
        return {"memory": "512Mi", "cpu": "500m"}

    def list_pods(self, namespace, *, label_selector=""):
        return list(self.pods.values())


class TestK8sRuntimeAdapter:
    def setup_method(self) -> None:
        self.client = FakeK8sClient()
        self.controller = K8sJobController(self.client)
        self.adapter = K8sRuntimeAdapter(self.controller)

    def test_is_runtime_adapter(self) -> None:
        assert isinstance(self.adapter, RuntimeAdapter)
        assert self.adapter.runtime_type == "kubernetes"

    def test_resolve_image_with_digest(self) -> None:
        result = self.adapter.resolve_image("test@sha256:" + "a" * 64)
        assert result.reference == "test@sha256:" + "a" * 64
        assert len(result.digests) == 1

    def test_resolve_image_with_tag(self) -> None:
        result = self.adapter.resolve_image("test:latest")
        assert result.reference == "test:latest"

    def test_create_and_inspect(self) -> None:
        spec = RuntimeContainerSpec(
            name="test-job", image_reference="test:latest",
            argv=("echo", "hello"),
        )
        image = ResolvedImage(reference="test:latest", image_id="test")
        ref = self.adapter.create(spec, image=image)
        assert ref.container_id != ""

        state = self.adapter.inspect(ref)
        assert state.state == "running"

    def test_stop_and_remove(self) -> None:
        spec = RuntimeContainerSpec(
            name="test-job", image_reference="test:latest",
            argv=("echo",),
        )
        image = ResolvedImage(reference="test:latest", image_id="test")
        ref = self.adapter.create(spec, image=image)

        report = self.adapter.stop(ref)
        assert report.stopped is True

        self.adapter.remove(ref)
        assert len(self.client.jobs) == 0

    def test_list_managed(self) -> None:
        spec = RuntimeContainerSpec(
            name="test-job", image_reference="test:latest",
            argv=("echo",),
        )
        image = ResolvedImage(reference="test:latest", image_id="test")
        self.adapter.create(spec, image=image)
        managed = self.adapter.list_managed()
        assert len(managed) >= 1
        assert managed[0].name == 'test-job'
        assert managed[0].container_id == 'uid-test-job'

    def test_retry_and_replacement_protected(self):
        spec = RuntimeContainerSpec(name='test-job', image_reference='test:latest', argv=('echo',),
                                    labels={'cda.scope': 't/p/w', 'cda.managed': '1',
                                            'chipdesign.io/job': 'spoof'})
        ref = self.adapter.create(spec, image=self.adapter.resolve_image('test:latest'))
        job = self.client.jobs[ref.name]
        assert job['metadata']['annotations']['cda.scope'] == 't/p/w'
        assert 'cda.scope' not in job['metadata']['labels']
        assert 'ttlSecondsAfterFinished' not in job['spec']
        job['status'] = {'failed': 1}
        assert self.adapter.inspect(ref).state == 'created'
        job['status']['conditions'] = [{'type': 'Failed', 'status': 'True',
                                        'lastTransitionTime': '2026-01-01T00:00:00Z'}]
        state = self.adapter.inspect(ref)
        assert state.state == 'exited' and state.finished_at is not None
        job['metadata']['uid'] = 'replacement'
        assert not self.adapter.stop(ref).stopped
        assert ref.name in self.client.jobs

    def test_pending_delete_is_not_stopped(self, monkeypatch):
        spec = RuntimeContainerSpec(name='test-job', image_reference='test:latest', argv=('echo',))
        ref = self.adapter.create(spec, image=self.adapter.resolve_image('test:latest'))
        monkeypatch.setattr(self.client, 'delete_job', lambda *a, **kw: self.client.jobs.pop(ref.name))
        assert not self.adapter.stop(ref).stopped
        assert not self.client.jobs and self.client.pods
        self.client.pods.clear()
        assert self.adapter.stop(ref).stopped
