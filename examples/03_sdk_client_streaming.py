"""[03] RemoteAgent 래퍼로 호출: 발견 → 실행 → 결과 수집 을 한 줄로.

AgentResult 하나에 text(사람용), data(프로그램용), state, task_id, 진행 메시지가 정리되어 나온다.
"""

import asyncio

import _common  # noqa: F401

from a2a_lab.orchestrator.client import RemoteAgent


async def main():
    _common.title("1) 스트리밍 호출 + 이벤트 콜백")
    researcher = await RemoteAgent.connect("http://127.0.0.1:9101")

    async def on_event(ev):
        print(f"   ↳ [{ev['kind']:<15}] {ev.get('state', ''):<10} {(ev.get('text') or '')[:70]!r}")

    r = await researcher.send("A2A 프로토콜의 장단점", on_event=on_event)
    print(f"state={r.state} latency={r.latency_ms}ms task_id={r.task_id}")
    print(r.text)

    _common.title("2) 구조화 결과(DataPart)를 프로그램에서 바로 사용")
    reviewer = await RemoteAgent.connect("http://127.0.0.1:9103")
    rv = await reviewer.send("", {"draft": "# 제목\n짧은 초안"})
    print("data =", rv.data)
    print("→ if rv.data['approved']: ... 처럼 분기에 바로 쓸 수 있음. score =", rv.data["score"])

    _common.title("3) 비스트리밍(동기) 클라이언트 — 이벤트 1개(완성된 Task)만 수신")
    calc = await RemoteAgent.connect("http://127.0.0.1:9105", streaming=False)
    r = await calc.send("", {"numbers": [10, 20, 30, 40]})
    print(f"events={r.event_count} data={r.data}")

    _common.title("4) 죽어 있는 에이전트 → connect(카드 발견) 단계에서 AgentCardResolutionError (send 단계 오류는 state='error' 로 반환)")
    try:
        await RemoteAgent.connect("http://127.0.0.1:9199")
    except Exception as e:
        print("connect 실패:", type(e).__name__, str(e)[:100])


asyncio.run(main())
