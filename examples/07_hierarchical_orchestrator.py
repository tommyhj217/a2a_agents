"""[07] 계층형: 오케스트레이터 자체도 A2A 에이전트다.

오케스트레이터(9100)는 /a2a 에 자신을 A2A 에이전트로 노출한다.
→ 다른 팀/상위 오케스트레이터는 내부 구성을 몰라도 '하나의 에이전트'로 호출할 수 있다.
  (팀 단위 에이전트 묶음을 캡슐화해서 서비스로 제공하는 구조)
"""

import asyncio

import _common  # noqa: F401

from a2a_lab.orchestrator.client import RemoteAgent


async def main():
    top = await RemoteAgent.connect("http://127.0.0.1:9100/a2a")
    print("카드:", top.name, "/", top.card.description)

    async def on_event(ev):
        if ev.get("text"):
            print(f"   ↳ {ev.get('state', ''):<10} {ev['text'][:90]}")

    r = await top.send("A2A 프로토콜 소개 글을 작성하고 영어로 번역해줘", on_event=on_event)
    print(f"\nstate={r.state} latency={r.latency_ms}ms data={r.data}")
    print(r.text[:500])


asyncio.run(main())
