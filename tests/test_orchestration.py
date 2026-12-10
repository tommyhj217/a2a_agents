"""2단계: 여러 에이전트를 엮는 오케스트레이션 패턴."""

import pytest

from a2a_lab.orchestrator import patterns
from a2a_lab.orchestrator.engine import Plan, Step, render


def test_template_render():
    ctx = {"goal": "G", "steps": {"a": {"text": "T", "data": {"v": 3.0, "obj": {"k": 1}}}}}
    assert render("{{goal}}-{{steps.a.text}}", ctx) == "G-T"
    assert render("{{steps.a.data.v}}", ctx) == 3.0  # 단독 템플릿은 타입 유지
    assert render("v={{steps.a.data.v}}", ctx) == "v=3"
    assert render({"x": "{{steps.a.data.obj}}"}, ctx) == {"x": {"k": 1}}


def test_plan_validation():
    with pytest.raises(ValueError, match="depends_on"):
        Plan("g", [Step("a", "writer"), Step("b", "writer", input="{{steps.a.text}}")]).validate()
    with pytest.raises(ValueError, match="순환"):
        Plan("g", [Step("a", "writer", depends_on=["b"]), Step("b", "writer", depends_on=["a"])]).validate()
    p = Plan("g", [Step("a", "x"), Step("b", "x"), Step("c", "x", depends_on=["a", "b"])])
    assert [[s.id for s in lv] for lv in p.levels()] == [["a", "b"], ["c"]]


async def test_sequential_pipeline(orch):
    res = await orch.run("A2A 프로토콜 소개 글 작성", mode="sequential")
    assert res["status"] == "completed"
    assert [s for s in res["steps"]] == ["research", "write", "review"]
    assert "리서치 노트" not in res["final_text"] and res["final_text"].startswith("#")
    types = [e["type"] for e in res["trace"]]
    assert types[0] == "run_started" and types[-1] == "run_finished" and "agent_event" in types


async def test_parallel_fanout_is_concurrent(orch):
    res = await orch.run("멀티 에이전트", mode="parallel")
    assert res["status"] == "completed"
    assert any(e["type"] == "parallel_batch" and len(e["steps"]) == 3 for e in res["trace"])
    r = res["steps"]
    # 세 리서치가 동시에 실행되었다면 총 시간이 (개별시간 합)보다 확실히 짧다
    total_research = sum(r[f"research_{i}"]["duration_ms"] for i in range(3))
    first_write = next(e for e in res["trace"] if e["type"] == "step_started" and e["step"] == "write")
    assert first_write["t_ms"] < total_research


async def test_rule_planner_translate_and_calc(orch):
    res = await orch.run("다음을 계산해줘 (12+8)*3", mode="auto")
    assert res["status"] == "completed" and res["final_data"]["value"] == 60
    res = await orch.run("A2A 소개 글을 작성하고 영어로 번역해줘", mode="auto")
    assert res["status"] == "completed"
    assert res["plan"]["final_step"] == "translate"
    assert res["final_data"]["target_lang"] == "en"


async def test_route(orch):
    agent, why = await patterns.route(orch.registry, "이 수식 계산 좀 해줘")
    assert agent == "calculator", why
    agent, _ = await patterns.route(orch.registry, "이 문장 번역해줘")
    assert agent == "translator"


async def test_review_loop_until_approved(orch):
    res = await orch.run("A2A 소개", mode="review_loop")
    # mock reviewer: 초안=6점(반려) → 개선판=8점(승인)
    assert res["status"] == "completed"
    assert [r["approved"] for r in res["rounds"]] == [False, True]


async def test_auto_answer_multi_turn_in_plan(orch):
    plan = Plan("t", [Step("tr", "translator", input="안녕하세요", auto_answer="ja")])
    res = await orch.engine.run(plan)
    assert res.status == "completed" and res.final_data["target_lang"] == "ja"
    assert any(e["type"] == "step_input_required" for e in res.trace)


async def test_failure_skips_dependents(orch):
    plan = Plan(
        "f",
        [
            Step("bad", "calculator", input="1/0", retries=0),
            Step("after", "writer", input="{{steps.bad.text}}", depends_on=["bad"]),
        ],
    )
    res = await orch.engine.run(plan)
    assert res.status == "failed"
    assert res.steps["bad"]["status"] == "failed" and res.steps["after"]["status"] == "skipped"


async def test_unknown_agent_in_plan_rejected(orch):
    with pytest.raises(ValueError, match="등록되지 않은"):
        await orch.engine.run(Plan("x", [Step("a", "nonexistent")]))
