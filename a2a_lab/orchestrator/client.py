"""원격 A2A 에이전트 호출 래퍼 (오케스트레이터 측 클라이언트).

'분산되어 실행 중인 에이전트를 가져와서 실행하고 결과물을 받아오는' 3단계를 캡슐화한다:

  1) 발견(Discover) : GET {base}/.well-known/agent-card.json  → AgentCard
  2) 실행(Execute)  : SendMessage (streaming 이면 SSE 로 Task/상태/아티팩트 이벤트 수신)
  3) 수집(Collect)  : 이벤트들을 AgentResult(text + data + state) 하나로 정리

오케스트레이터 코드는 A2A 프로토콜 세부사항(protobuf, JSON-RPC, SSE)을 몰라도 되고
`await agent.send("...")` → `AgentResult` 만 다루면 된다.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable

import httpx
from a2a.client import A2ACardResolver, A2AClientError, Client, ClientConfig, ClientFactory
from a2a.helpers import get_data_parts, get_text_parts, new_data_part, new_message, new_text_part
from a2a.types import AgentCard, GetTaskRequest, Role, SendMessageRequest, StreamResponse, TaskState
from google.protobuf.json_format import MessageToDict

log = logging.getLogger(__name__)

TERMINAL = {
    TaskState.TASK_STATE_COMPLETED,
    TaskState.TASK_STATE_FAILED,
    TaskState.TASK_STATE_CANCELED,
    TaskState.TASK_STATE_REJECTED,
}
INTERRUPTED = {TaskState.TASK_STATE_INPUT_REQUIRED, TaskState.TASK_STATE_AUTH_REQUIRED}


def state_name(state: int) -> str:
    return TaskState.Name(state).removeprefix("TASK_STATE_").lower().replace("_", "-")


EventCallback = Callable[[dict], Awaitable[None]]


def default_http_client(api_key: str | None = None, timeout: float = 300.0) -> httpx.AsyncClient:
    """LLM 에이전트는 응답이 느릴 수 있으므로 read timeout 을 넉넉하게 (httpx 기본 5초는 너무 짧다)."""
    headers = {"X-API-Key": api_key} if api_key else {}
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5.0), headers=headers)


@dataclass
class AgentResult:
    agent: str
    state: str = "unknown"  # completed | failed | rejected | canceled | input-required | error(전송 실패)
    text: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    task_id: str = ""
    context_id: str = ""
    latency_ms: int = 0
    question: str = ""  # input-required 일 때 에이전트가 되물은 내용
    error: str = ""
    progress: list[str] = field(default_factory=list)  # working 상태 메시지
    event_count: int = 0

    @property
    def ok(self) -> bool:
        return self.state == "completed"

    @property
    def needs_input(self) -> bool:
        return self.state in ("input-required", "auth-required")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ok"] = self.ok
        return d


class RemoteAgent:
    """하나의 원격 A2A 에이전트에 대한 핸들."""

    def __init__(self, base_url: str, card: AgentCard, client: Client, http: httpx.AsyncClient):
        self.base_url = base_url.rstrip("/")
        self.card = card
        self._client = client
        self._http = http

    # ---------------------------------------------------------------- 1) 발견
    @classmethod
    async def connect(
        cls,
        base_url: str,
        *,
        http: httpx.AsyncClient | None = None,
        api_key: str | None = None,
        streaming: bool = True,
    ) -> "RemoteAgent":
        http = http or default_http_client(api_key)
        card = await A2ACardResolver(http, base_url).get_agent_card()
        # ClientFactory 가 카드의 supported_interfaces 를 보고 JSON-RPC/REST 중 적절한 transport 를 고른다
        client = ClientFactory(ClientConfig(httpx_client=http, streaming=streaming)).create(card)
        return cls(base_url, card, client, http)

    @property
    def name(self) -> str:
        return self.card.name

    @property
    def key(self) -> str:
        """짧은 별칭: 'Researcher Agent' → 'researcher'"""
        return self.card.name.split()[0].lower()

    @property
    def streaming(self) -> bool:
        return self.card.capabilities.streaming

    def skills(self) -> list[dict]:
        return [
            {"id": s.id, "name": s.name, "description": s.description, "tags": list(s.tags), "examples": list(s.examples)}
            for s in self.card.skills
        ]

    def card_dict(self) -> dict:
        return MessageToDict(self.card)

    # ---------------------------------------------------------------- 2) 실행 + 3) 수집
    async def send(
        self,
        text: str = "",
        data: dict | None = None,
        *,
        task_id: str | None = None,
        context_id: str | None = None,
        timeout: float = 300.0,
        on_event: EventCallback | None = None,
    ) -> AgentResult:
        """메시지를 보내고 terminal/interrupted 상태가 될 때까지 이벤트를 모아 AgentResult 로 반환.

        - task_id 를 주면 기존 Task 를 이어서 진행 (input-required 에 대한 답변)
        - context_id 를 주면 같은 대화 맥락으로 묶임
        - 전송 실패/타임아웃도 예외 대신 state='error' 결과로 돌려준다 (오케스트레이터가 정책적으로 처리)
        """
        parts = []
        if text:
            parts.append(new_text_part(text))
        if data:
            parts.append(new_data_part(data))
        msg = new_message(parts, context_id=context_id, task_id=task_id, role=Role.ROLE_USER)
        result = AgentResult(agent=self.key)
        t0 = time.perf_counter()
        try:
            await asyncio.wait_for(self._consume(SendMessageRequest(message=msg), result, on_event), timeout)
        except asyncio.TimeoutError:
            result.state, result.error = "error", f"timeout after {timeout}s"
        except (A2AClientError, httpx.HTTPError) as e:
            result.state, result.error = "error", f"{type(e).__name__}: {e}"
        except Exception as e:  # SDK 가 서버 JSON-RPC 에러를 다른 예외로 올리는 경우 포함
            result.state, result.error = "error", f"{type(e).__name__}: {e}"
        result.latency_ms = int((time.perf_counter() - t0) * 1000)
        return result

    async def _consume(self, req: SendMessageRequest, r: AgentResult, on_event: EventCallback | None) -> None:
        async for ev in self._client.send_message(req):
            r.event_count += 1
            await self._apply(ev, r)
            if on_event:
                await on_event({"agent": self.key, "kind": ev.WhichOneof("payload"), **_summary(ev)})

    async def _apply(self, ev: StreamResponse, r: AgentResult) -> None:
        kind = ev.WhichOneof("payload")
        if kind == "message":  # 에이전트가 Task 없이 바로 메시지로 답한 경우 (단순 에이전트)
            m = ev.message
            r.text = "\n".join(get_text_parts(list(m.parts)))
            r.data.update(_merge_data(get_data_parts(list(m.parts))))
            r.context_id = m.context_id
            r.state = "completed"
        elif kind == "task":  # 비스트리밍이면 완성된 Task 하나만 옴, 스트리밍이면 첫 이벤트
            t = ev.task
            r.task_id, r.context_id = t.id, t.context_id
            r.state = state_name(t.status.state)
            if t.artifacts:
                r.text, r.data = "", {}
                for a in t.artifacts:
                    self._add_parts(r, a.parts)
            self._status_message(r, t.status)
        elif kind == "status_update":
            u = ev.status_update
            r.task_id, r.context_id = u.task_id, u.context_id
            r.state = state_name(u.status.state)
            self._status_message(r, u.status)
        elif kind == "artifact_update":
            a = ev.artifact_update
            self._add_parts(r, a.artifact.parts)

    @staticmethod
    def _add_parts(r: AgentResult, parts) -> None:
        txt = "\n".join(get_text_parts(list(parts)))
        if txt:
            r.text = f"{r.text}\n{txt}".strip() if r.text else txt
        r.data.update(_merge_data(get_data_parts(list(parts))))

    @staticmethod
    def _status_message(r: AgentResult, status) -> None:
        if not status.HasField("message"):
            return
        txt = "\n".join(get_text_parts(list(status.message.parts)))
        if status.state == TaskState.TASK_STATE_WORKING:
            r.progress.append(txt)
        elif status.state in INTERRUPTED:
            r.question = txt
        elif status.state in TERMINAL and status.state != TaskState.TASK_STATE_COMPLETED:
            r.error = txt

    async def get_task(self, task_id: str) -> dict:
        """폴링/비동기 패턴: task_id 로 현재 상태 조회."""
        t = await self._client.get_task(GetTaskRequest(id=task_id))
        return MessageToDict(t)

    async def close(self) -> None:
        await self._client.close()


def _merge_data(items: list) -> dict:
    out: dict = {}
    for d in items:
        if isinstance(d, dict):
            out.update(d)
        else:
            out.setdefault("values", []).append(d)
    return out


def _summary(ev: StreamResponse) -> dict:
    """UI/트레이스용 이벤트 요약."""
    kind = ev.WhichOneof("payload")
    if kind == "task":
        return {"task_id": ev.task.id, "state": state_name(ev.task.status.state)}
    if kind == "status_update":
        s = ev.status_update.status
        msg = "\n".join(get_text_parts(list(s.message.parts))) if s.HasField("message") else ""
        return {"task_id": ev.status_update.task_id, "state": state_name(s.state), "text": msg}
    if kind == "artifact_update":
        a = ev.artifact_update.artifact
        return {"task_id": ev.artifact_update.task_id, "artifact": a.name, "text": "\n".join(get_text_parts(list(a.parts)))[:300]}
    if kind == "message":
        return {"text": "\n".join(get_text_parts(list(ev.message.parts)))[:300]}
    return {}
