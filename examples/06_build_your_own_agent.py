"""[06] 나만의 에이전트 만들기 → 띄우기 → 판별 → 오케스트레이터에 붙이기.

~30줄로 새 A2A 에이전트(감성 분석)를 만들고 9106 포트로 띄운 뒤,
probe 로 '쓸 수 있는지' 판별하고, 오케스트레이터 레지스트리에 추가해서 계획에 사용한다.
"""

import asyncio

import _common  # noqa: F401
import uvicorn
from a2a.types import AgentSkill

from a2a_lab.common.executor import AgentInput, AgentOutput, Progress, SkillAgentExecutor
from a2a_lab.common.server import build_agent_app, build_agent_card
from a2a_lab.orchestrator.engine import Plan, Step
from a2a_lab.orchestrator.probe import probe
from a2a_lab.orchestrator.service import Orchestrator

PORT = 9106


# ---- 1) 에이전트 로직: handle() 하나만 구현 -------------------------------------------
class SentimentExecutor(SkillAgentExecutor):
    agent_name = "sentiment"
    POS, NEG = ("좋", "훌륭", "만족", "감사", "great", "good"), ("나쁘", "불만", "최악", "느리", "bad", "slow")

    async def handle(self, inp: AgentInput, progress: Progress) -> AgentOutput:
        text = inp.data.get("text") or inp.text
        score = sum(w in text for w in self.POS) - sum(w in text for w in self.NEG)
        label = "positive" if score > 0 else "negative" if score < 0 else "neutral"
        return AgentOutput(text=f"{label} ({score:+d})", data={"label": label, "score": score})


# ---- 2) 카드: 무엇을 할 수 있는지 광고 ----------------------------------------------------
card = build_agent_card(
    name="Sentiment Agent",
    description="텍스트의 감성을 positive/negative/neutral 로 분류",
    url=f"http://127.0.0.1:{PORT}",
    skills=[AgentSkill(id="sentiment", name="감성 분석", description="text → {label, score}", tags=["sentiment", "감성"], examples=["서비스가 정말 좋았어요"])],
)
app = build_agent_app(card, SentimentExecutor())


async def main():
    server = uvicorn.Server(uvicorn.Config(app, port=PORT, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)

    _common.title("3) 판별: 이 새 에이전트를 가져다 쓸 수 있는가?")
    print((await probe(f"http://127.0.0.1:{PORT}")).render())

    _common.title("4) 기존 오케스트레이터에 등록하고 다른 에이전트와 엮기")
    o = await Orchestrator().start()
    await o.registry.discover([f"http://127.0.0.1:{PORT}"])  # 동적 추가
    print("에이전트:", list(o.registry.agents))
    plan = Plan(
        goal="고객 리뷰 분석",
        steps=[
            Step("s1", "sentiment", data={"text": "배송은 느리지만 제품은 훌륭하고 만족합니다"}),
            Step("s2", "sentiment", data={"text": "최악의 경험, 불만이 많습니다"}),
            Step("stats", "calculator", data={"numbers": ["{{steps.s1.data.score}}", "{{steps.s2.data.score}}"]}, depends_on=["s1", "s2"]),
        ],
    )
    res = await o.engine.run(plan)
    for sid, st in res.steps.items():
        print(f"  {sid:<6} {st['agent']:<10} {st['status']:<10} {st['result']['text']}")
    await o.close()
    server.should_exit = True
    await task


asyncio.run(main())
