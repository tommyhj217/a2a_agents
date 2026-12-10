"""[04] Multi-turn: 에이전트가 되묻는 경우 (input-required) 처리.

1차: "안녕하세요" → translator 가 '어떤 언어로?' 라고 되물음 (state=input-required)
2차: 같은 task_id/context_id 로 "ja" 를 보내면 같은 Task 가 재개되어 completed
"""

import asyncio

import _common  # noqa: F401

from a2a_lab.orchestrator.client import RemoteAgent


async def main():
    tr = await RemoteAgent.connect("http://127.0.0.1:9104")
    _common.title("1차 호출")
    r1 = await tr.send("회의는 오후 3시에 시작합니다.")
    print(f"state={r1.state}  question={r1.question!r}  task_id={r1.task_id}")

    _common.title("2차 호출 (같은 task_id 로 답변)")
    r2 = await tr.send("ja", task_id=r1.task_id, context_id=r1.context_id)
    print(f"state={r2.state}  same_task={r2.task_id == r1.task_id}")
    print(r2.text, r2.data)

    _common.title("작업 이력 (GetTask)")
    t = await tr.get_task(r1.task_id)
    for h in t.get("history", []):
        print(f"  {h['role']:<11} {h['parts'][0].get('text', '')[:60]}")


asyncio.run(main())
