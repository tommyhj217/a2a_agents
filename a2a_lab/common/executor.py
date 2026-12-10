"""에이전트 실행기(AgentExecutor) 베이스.

A2A 서버 측에서 '실제 일'을 하는 곳. A2A SDK 의 AgentExecutor 를 감싸서
Task 생명주기를 표준화한다:

    submitted ─▶ working(진행 메시지 N개) ─▶ artifact(결과) ─▶ completed
                                         └──▶ failed (예외 발생 시)
                                         └──▶ input-required (추가 입력 필요 시)

서브클래스는 `handle(inp, progress)` 하나만 구현하면 된다.
"""

from __future__ import annotations

import logging
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from a2a.helpers import get_data_parts, get_text_parts, new_data_part, new_task_from_user_message, new_text_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import TaskUpdater
from a2a.types import Role, TaskState

log = logging.getLogger(__name__)

Progress = Callable[[str], Awaitable[None]]


@dataclass
class AgentInput:
    """원격 호출자가 보낸 메시지를 에이전트가 쓰기 쉬운 형태로 변환한 것."""

    text: str
    data: dict[str, Any] = field(default_factory=dict)  # DataPart 로 받은 구조화 입력(병합)
    context_id: str = ""
    task_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    history: list[str] = field(default_factory=list)  # 같은 Task 의 이전 사용자 메시지들 (multi-turn 재개 시)
    resumed: bool = False  # input-required 이후 같은 task_id 로 다시 들어온 호출인지


@dataclass
class AgentOutput:
    text: str = ""
    data: dict[str, Any] | None = None  # 구조화 결과 (DataPart 로 전송)
    artifact_name: str = "result"
    needs_input: str | None = None  # 값이 있으면 input-required 로 전환하고 이 질문을 돌려줌


class InputError(ValueError):
    """잘못된 입력 → 작업을 rejected 로 처리."""


class SkillAgentExecutor(AgentExecutor):
    """모든 샘플 에이전트가 상속하는 베이스."""

    agent_name: str = "agent"

    async def handle(self, inp: AgentInput, progress: Progress) -> AgentOutput:  # pragma: no cover
        raise NotImplementedError

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        msg = context.message
        task = context.current_task
        resumed = task is not None
        if task is None:  # 신규 작업: Task 객체를 먼저 발행해야 클라이언트가 task_id 를 받는다
            task = new_task_from_user_message(msg)
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)

        data: dict[str, Any] = {}
        for d in get_data_parts(list(msg.parts)):
            if isinstance(d, dict):
                data.update(d)
        inp = AgentInput(
            text="\n".join(get_text_parts(list(msg.parts))).strip(),
            data=data,
            context_id=task.context_id,
            task_id=task.id,
            metadata=dict(context.metadata or {}),
            resumed=resumed,
            history=[
                "\n".join(get_text_parts(list(h.parts)))
                for h in (task.history if resumed else [])
                if h.role == Role.ROLE_USER and h.message_id != msg.message_id
            ],
        )

        async def progress(text: str) -> None:
            await updater.update_status(
                TaskState.TASK_STATE_WORKING,
                message=new_text_message(text, context_id=task.context_id, task_id=task.id),
            )

        t0 = time.perf_counter()
        await progress(f"{self.agent_name}: 작업 시작")
        try:
            out = await self.handle(inp, progress)
        except InputError as e:
            await updater.reject(new_text_message(f"입력 오류: {e}", context_id=task.context_id, task_id=task.id))
            return
        except Exception as e:  # 에이전트 내부 오류는 failed 상태로 '정상 전달' (서버는 죽지 않음)
            log.exception("%s failed", self.agent_name)
            await updater.failed(
                new_text_message(
                    f"{self.agent_name} 실패: {type(e).__name__}: {e}",
                    context_id=task.context_id,
                    task_id=task.id,
                )
            )
            log.debug(traceback.format_exc())
            return

        if out.needs_input:
            await updater.requires_input(new_text_message(out.needs_input, context_id=task.context_id, task_id=task.id))
            return

        parts = []
        if out.text:
            parts.append(new_text_part(out.text))
        if out.data is not None:
            parts.append(new_data_part(out.data))
        elapsed = int((time.perf_counter() - t0) * 1000)
        await updater.add_artifact(parts, name=out.artifact_name, metadata={"agent": self.agent_name, "elapsed_ms": elapsed})
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task
        resumed = task is not None
        if task is None:
            return
        updater = TaskUpdater(event_queue, task.id, task.context_id)
        await updater.cancel()
