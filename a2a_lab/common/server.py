"""A2A 서버(에이전트) 공통 부트스트랩.

하나의 에이전트 = 하나의 HTTP 서비스:
  GET  /.well-known/agent-card.json  ← 에이전트 카드 (발견/디스커버리)
  POST /                              ← JSON-RPC 바인딩 (SendMessage, GetTask, ...)
  POST /v1/message:send 등            ← HTTP+JSON(REST) 바인딩
  GET  /healthz                       ← 운영용 헬스체크 (A2A 표준 아님)
"""

from __future__ import annotations

import logging
import os

from a2a.server.request_handlers import DefaultRequestHandlerV2
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes, create_rest_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentProvider,
    AgentSkill,
    APIKeySecurityScheme,
    SecurityRequirement,
    SecurityScheme,
    StringList,
)
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from a2a_lab.common.executor import SkillAgentExecutor
from a2a_lab.config import get_settings

API_KEY_HEADER = "X-API-Key"
PUBLIC_PATHS = ("/.well-known/", "/healthz")


def build_agent_card(
    *,
    name: str,
    description: str,
    url: str,
    skills: list[AgentSkill],
    version: str = "0.1.0",
    streaming: bool = True,
    api_key_required: bool = False,
) -> AgentCard:
    card = AgentCard(
        name=name,
        description=description,
        version=version,
        provider=AgentProvider(organization="a2a-lab", url="https://example.invalid"),
        supported_interfaces=[
            # 첫 번째가 '선호' 바인딩. 같은 서버에 JSON-RPC 와 REST 를 함께 노출
            AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0"),
            AgentInterface(url=url, protocol_binding="HTTP+JSON", protocol_version="1.0"),
        ],
        capabilities=AgentCapabilities(streaming=streaming, push_notifications=False),
        default_input_modes=["text/plain", "application/json"],
        default_output_modes=["text/plain", "application/json"],
        skills=skills,
    )
    if api_key_required:
        card.security_schemes["apiKey"].CopyFrom(
            SecurityScheme(api_key_security_scheme=APIKeySecurityScheme(location="header", name=API_KEY_HEADER))
        )
        card.security_requirements.append(SecurityRequirement(schemes={"apiKey": StringList(list=[])}))
    return card


class ApiKeyMiddleware(BaseHTTPMiddleware):
    """아주 단순한 공유키 인증. 서비스 단계에서는 Entra ID(OAuth2) / mTLS 로 교체."""

    def __init__(self, app, api_key: str):
        super().__init__(app)
        self.api_key = api_key

    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith(PUBLIC_PATHS) or request.headers.get(API_KEY_HEADER) == self.api_key:
            return await call_next(request)
        return JSONResponse({"error": "unauthorized"}, status_code=401)


def build_agent_app(
    card: AgentCard, executor: SkillAgentExecutor, *, api_key: str | None = None, v03_compat: bool = True
) -> Starlette:
    """v03_compat=True: A2A-Version 헤더가 없거나 0.3 인 구버전 클라이언트(다른 프레임워크)도 같은 엔드포인트로 수용."""
    handler = DefaultRequestHandlerV2(agent_executor=executor, task_store=InMemoryTaskStore(), agent_card=card)

    async def healthz(_: Request):
        return JSONResponse({"status": "ok", "agent": card.name})

    routes = [
        *create_agent_card_routes(card),
        *create_jsonrpc_routes(handler, rpc_url="/", enable_v0_3_compat=v03_compat),
        *create_rest_routes(handler, enable_v0_3_compat=v03_compat),
        Route("/healthz", healthz),
    ]
    app = Starlette(routes=routes)
    if api_key:
        app.add_middleware(ApiKeyMiddleware, api_key=api_key)
    return app


def serve(app_factory, port: int) -> None:
    """`python -m a2a_lab.agents.xxx` 로 단독 실행할 때 사용."""
    import uvicorn

    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(levelname)s %(message)s")
    s = get_settings()
    port = int(os.environ.get("PORT", port))
    uvicorn.run(app_factory(port), host=s.host, port=port, log_level="warning")
