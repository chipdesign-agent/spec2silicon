"""集群内客户端：固定 API 地址，不读取宿主 kubeconfig，不跟随重定向。"""
from __future__ import annotations

import re
import ssl
from pathlib import Path
from typing import Any

import httpx

from app.errors import ConfigurationError, IsolationUnavailableError

_ACCOUNT = Path('/var/run/secrets/kubernetes.io/serviceaccount')


class ClusterClient:
    def __init__(self) -> None:
        if not all((_ACCOUNT / key).is_file() for key in ('ca.crt', 'token')):
            raise ConfigurationError('UNSUPPORTED: 缺少集群 ServiceAccount 凭据')
        self._tls = ssl.create_default_context(cafile=str(_ACCOUNT / 'ca.crt'))

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        token = (_ACCOUNT / 'token').read_text(encoding='utf-8').strip()
        with httpx.Client(base_url='https://kubernetes.default.svc', verify=self._tls,
                          trust_env=False, timeout=15) as client:
            headers = {'Authorization': f'Bearer {token}'}
            if method == 'PATCH':
                headers['Content-Type'] = 'application/merge-patch+json'
            response = client.request(method, path, headers=headers, **kwargs)
        if not response.is_success and not (method == 'GET' and response.status_code == 404):
            raise IsolationUnavailableError('Kubernetes 请求失败', status=response.status_code)
        return response

    @staticmethod
    def _path(namespace: str, resource: str, name: str | None = None) -> str:
        for value in (namespace, name) if name is not None else (namespace,):
            if not re.fullmatch(r'[a-z0-9][a-z0-9.-]*', value):
                raise ConfigurationError('Kubernetes 资源名非法')
        prefix = '/apis/batch/v1' if resource == 'jobs' else '/api/v1'
        base = f'{prefix}/namespaces/{namespace}/{resource}'
        return base if name is None else f'{base}/{name}'

    def _list(self, path: str, selector: str) -> list[dict[str, Any]]:
        params = {'labelSelector': selector, 'limit': '200'}
        items = []
        for _ in range(100):
            page = self._request('GET', path, params=params).raise_for_status().json()
            items.extend(page['items'])
            cursor = page['metadata'].get('continue')
            if not cursor:
                return items
            params['continue'] = cursor
        raise IsolationUnavailableError('集群清单超过扫描上限')

    def list_jobs(self, namespace: str, *, label_selector: str) -> list[dict[str, Any]]:
        return self._list(self._path(namespace, 'jobs'), label_selector)

    def list_pods(self, namespace: str, *, label_selector: str = '') -> list[dict[str, Any]]:
        return self._list(self._path(namespace, 'pods'), label_selector)

    def get_job(self, namespace: str, name: str) -> dict[str, Any]:
        response = self._request('GET', self._path(namespace, 'jobs', name))
        if response.status_code == 404 and response.json().get('reason') == 'NotFound':
            return {}
        return response.raise_for_status().json()

    def create_job(self, namespace: str, manifest: dict[str, Any]) -> dict[str, Any]:
        return self._request('POST', self._path(namespace, 'jobs'), json=manifest).json()

    def patch_job(self, namespace: str, name: str, metadata: dict[str, Any], spec: dict[str, Any]) -> None:
        identity = {key: metadata[key] for key in ('uid', 'resourceVersion')}
        self._request('PATCH', self._path(namespace, 'jobs', name), json={'metadata': identity, 'spec': spec})

    def delete_job(self, namespace: str, name: str, *, uid: str, resource_version: str,
                   grace_period_s: int = 10) -> None:
        self._request('DELETE', self._path(namespace, 'jobs', name), json={
            'kind': 'DeleteOptions', 'apiVersion': 'v1', 'propagationPolicy': 'Foreground',
            'gracePeriodSeconds': grace_period_s,
            'preconditions': {'uid': uid, 'resourceVersion': resource_version},
        })

    def get_pod_logs(self, namespace: str, pod_name: str, *, tail_lines: int = 5000) -> str:
        path = self._path(namespace, 'pods', pod_name) + '/log'
        return self._request('GET', path, params={'tailLines': tail_lines, 'container': 'eda'}).raise_for_status().text

    def full_pod_log(self, namespace: str, pod_name: str) -> bytes:
        path = self._path(namespace, 'pods', pod_name) + '/log'
        limit = 64 * 1024 * 1024
        data = self._request('GET', path, params={'container': 'eda', 'limitBytes': limit + 1}).raise_for_status().content
        if len(data) > limit:
            raise IsolationUnavailableError('Pod 日志超过归档上限，保留实例')
        return data

    def get_pod_metrics(self, namespace: str, pod_name: str) -> dict[str, Any] | None:
        path = self._path(namespace, 'pods', pod_name).replace('/api/v1/', '/apis/metrics.k8s.io/v1beta1/')
        response = self._request('GET', path)
        if response.status_code == 404:
            return None
        return next((c['usage'] for c in response.json()['containers'] if c['name'] == 'eda'), None)
