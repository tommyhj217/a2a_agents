"""내 A2A 에이전트 템플릿: 이 파일을 복사해서 handle() 만 고치면 됩니다.

실행 (Windows PowerShell / macOS / Linux 공통):
    python templates/my_agent.py                    # http://127.0.0.1:9106
    python templates/my_agent.py --port 9107 --name echo2

붙이기 (오케스트레이터가 떠 있을 때, 다른 터미널에서):
    python -m a2a_lab.cli probe  http://127.0.0.1:9106       # 쓸 수 있는지 판별 (C1~C10)
    python -m a2a_lab.cli attach http://127.0.0.1:9106       # 실행 중인 오케스트레이터/대시보드에 등록
    python -m a2a_lab.cli call my_agent "안녕" --with http://127.0.0.1:9106   # 1회성으로 붙여 호출

A2A 관점에서 이 파일이 하는 일은 세 가지뿐입니다.
  1) Agent Card 광고      GET /.well-known/agent-card.json   (이름·설명·skills → 플래너가 이걸 읽고 고름)
  2) 메시지 처리          POST /  (JSON-RPC SendMessage / SendStreamingMessage)
  3) Task 상태 보고       working → (progress 메시지) → artifact → completed / failed / input-required
2)·3)은 SkillAgentExecutor 가 대신 해 주므로, 여러분은 handle() 안의 '일'만 작성하면 됩니다.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # pip install 없이 저장소에서 바로 실행
os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")

from a2a.types import AgentSkill  # noqa: E402

from a2a_lab import safe_console  # noqa: E402
from a2a_lab.common.executor import AgentInput, AgentOutput, InputError, Progress, SkillAgentExecutor  # noqa: E402
from a2a_lab.common.server import build_agent_app, build_agent_card  # noqa: E402
from a2a_lab.config import get_settings  # noqa: E402


class MyExecutor(SkillAgentExecutor):
    agent_name = "my_agent"

    async def handle(self, inp: AgentInput, progress: Progress) -> AgentOutput:
        # inp.text : 사람이 보낸 텍스트 (TextPart)
        # inp.data : 프로그램이 보낸 구조화 입력 (DataPart, dict)  예) {"text": "...", "upper": true}
        text = str(inp.data.get("text") or inp.text).strip()

        # ── 예시 ①: 입력 검증 실패 → Task 가 failed/rejected 로 끝나고 호출자에게 이유가 전달됨
        if not text:
            raise InputError("빈 입력입니다. text 또는 data.text 를 보내 주세요.")

        # ── 예시 ②: 되묻기(multi-turn) → input-required. 호출자가 같은 task_id 로 답하면 이어서 실행
        if text == "?":
            return AgentOutput(needs_input="무엇을 도와드릴까요? 문장을 보내 주세요.")

        # ── 예시 ③: 진행 상황 → 호출자에게 SSE status_update 로 실시간 전달
        await progress("글자 수 세는 중…")

        # ── 여기를 여러분의 로직으로 바꾸세요 (LLM 호출: from a2a_lab.llm import get_llm) ──
        result = text.upper() if inp.data.get("upper") else text
        stats = {"chars": len(text), "words": len(text.split())}

        # text = 사람용 결과, data = 다른 에이전트/오케스트레이터가 {{steps.<id>.data.chars}} 로 쓸 구조화 결과
        return AgentOutput(text=f"echo: {result}  ({stats['words']} words, {stats['chars']} chars)", data={"echo": result, **stats})


def create_app(port: int, name: str = "my_agent"):
    s = get_settings()
    MyExecutor.agent_name = name
    card = build_agent_card(
        name=name,
        description="입력 문장을 되돌려주고 글자 수/단어 수를 세는 예제 에이전트 (템플릿)",
        url=s.public_url(port),  # 카드에 광고할 '밖에서 보이는' 주소. 다른 PC/컨테이너면 A2A_PUBLIC_BASE 로 지정
        skills=[
            AgentSkill(
                id="echo",
                name="에코 + 글자 수",
                description="text(또는 data.text)를 그대로 돌려주고 {echo, chars, words} 를 반환한다. data.upper=true 면 대문자.",
                tags=["echo", "count", "글자수", "에코"],
                examples=["안녕하세요 A2A", '{"text": "hello", "upper": true}'],
            )
        ],
        api_key_required=bool(s.api_key),
    )
    return build_agent_app(card, MyExecutor(), api_key=s.api_key or None)


def main() -> None:
    import uvicorn

    safe_console()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 9106)))
    ap.add_argument("--name", default="my_agent", help="카드 이름 = 오케스트레이터에서 부를 key")
    a = ap.parse_args()
    s = get_settings()
    print(f"{a.name} 에이전트 → {s.public_url(a.port)}   (카드: {s.public_url(a.port)}/.well-known/agent-card.json)  Ctrl+C 로 종료")
    uvicorn.run(create_app(a.port, a.name), host=s.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
