"""테스트/학습용: 포트를 열지 않고 여러 에이전트 ASGI 앱을 하나의 httpx 클라이언트로 라우팅.

host:port → ASGI app 매핑으로, 실제 네트워크 없이도 '분산 에이전트' 를 흉내낸다.
"""

from __future__ import annotations

import importlib

import httpx

from a2a_lab.agents import AGENT_MODULES
from a2a_lab.config import DEFAULT_AGENT_PORTS


class MultiASGITransport(httpx.AsyncBaseTransport):
    def __init__(self, apps: dict[str, object]):
        self._t = {k: httpx.ASGITransport(app=v) for k, v in apps.items()}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host}:{request.url.port}"
        if key not in self._t:
            raise httpx.ConnectError(f"no agent at {key}", request=request)
        return await self._t[key].handle_async_request(request)


def in_process_agents(names: list[str] | None = None, headers: dict | None = None) -> tuple[httpx.AsyncClient, list[str]]:
    names = names or list(AGENT_MODULES)
    apps, urls = {}, []
    for n in names:
        port = DEFAULT_AGENT_PORTS[n]
        apps[f"127.0.0.1:{port}"] = importlib.import_module(AGENT_MODULES[n]).create_app(port)
        urls.append(f"http://127.0.0.1:{port}")
    return httpx.AsyncClient(transport=MultiASGITransport(apps), timeout=60, headers=headers or {}), urls
