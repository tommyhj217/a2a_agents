"""[05] 오케스트레이션 패턴 비교: sequential / parallel / route / review_loop / auto(planner).

각 패턴의 실행 시간과 스텝 구성을 비교해 본다. (MOCK_LATENCY_MS 로 지연을 키우면 병렬 효과가 더 잘 보임)
"""

import asyncio
import sys

import _common  # noqa: F401

from a2a_lab.orchestrator.service import Orchestrator

GOAL = sys.argv[1] if len(sys.argv) > 1 else "멀티 에이전트 시스템 소개 글"


async def main():
    o = await Orchestrator().start()
    print("에이전트:", list(o.registry.agents))
    try:
        for mode in ("sequential", "parallel", "route", "review_loop", "auto"):
            _common.title(f"mode = {mode}")
            if mode not in ("review_loop",):
                p = await o.plan(GOAL, mode)
                for lv_i, lv in enumerate(p.levels()):
                    print(f"  level {lv_i}: " + " | ".join(f"{s.id}({s.agent})" for s in lv))
                print("  rationale:", p.rationale)
            res = await o.run(GOAL, mode)
            print(f"  → status={res['status']}  duration={res.get('duration_ms')}ms")
            if res.get("rounds"):
                print("  rounds:", res["rounds"])
            print("  final:", (res.get("final_text") or "")[:120].replace("\n", " "), "…")
    finally:
        await o.close()


asyncio.run(main())
