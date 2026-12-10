"""Calculator 에이전트: LLM 없이 동작하는 결정적(deterministic) 도구형 에이전트.

포인트: A2A 에이전트가 꼭 LLM 일 필요는 없다. 레거시 API/계산기/DB 조회도 A2A 로 감싸면
오케스트레이터 입장에서는 똑같이 '발견하고 호출할 수 있는 에이전트'가 된다.
"""

import ast
import operator as op
import statistics

from a2a.types import AgentSkill

from a2a_lab.common.executor import AgentInput, AgentOutput, InputError, Progress, SkillAgentExecutor
from a2a_lab.common.server import build_agent_app, build_agent_card, serve
from a2a_lab.config import DEFAULT_AGENT_PORTS, get_settings

NAME = "calculator"
_OPS = {
    ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
    ast.Pow: op.pow, ast.Mod: op.mod, ast.FloorDiv: op.floordiv, ast.USub: op.neg, ast.UAdd: op.pos,
}


def safe_eval(expr: str) -> float:
    """eval() 대신 AST 화이트리스트로 사칙연산만 허용 (원격 입력은 항상 신뢰하지 않는다)."""

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            if isinstance(node.op, ast.Pow) and abs(ev(node.right)) > 100:
                raise InputError("지수가 너무 큽니다")
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        raise InputError(f"허용되지 않는 식: {ast.dump(node)[:60]}")

    try:
        return ev(ast.parse(expr.replace("×", "*").replace("÷", "/").replace("^", "**"), mode="eval"))
    except SyntaxError as e:
        raise InputError(f"수식 파싱 실패: {expr!r}") from e
    except ZeroDivisionError as e:
        raise InputError("0으로 나눌 수 없습니다") from e


class CalculatorExecutor(SkillAgentExecutor):
    agent_name = NAME

    async def handle(self, inp: AgentInput, progress: Progress) -> AgentOutput:
        if "numbers" in inp.data:  # 통계 스킬
            nums = [float(x) for x in inp.data["numbers"]]
            if not nums:
                raise InputError("numbers 가 비어 있습니다")
            res = {
                "count": len(nums), "sum": sum(nums), "mean": statistics.fmean(nums),
                "min": min(nums), "max": max(nums), "median": statistics.median(nums),
            }
            return AgentOutput(text=", ".join(f"{k}={v:g}" for k, v in res.items()), data=res, artifact_name="stats")
        expr = str(inp.data.get("expression") or inp.text).strip()
        # "계산: 1+2" 처럼 앞에 설명이 붙어도 마지막 ':' 뒤만 사용
        if ":" in expr:
            expr = expr.rsplit(":", 1)[1].strip()
        value = safe_eval(expr)
        return AgentOutput(text=f"{expr} = {value:g}", data={"expression": expr, "value": value}, artifact_name="calc")


SKILLS = [
    AgentSkill(
        id="calculate",
        name="수식 계산",
        description="사칙연산 수식(text 또는 data.expression)을 계산해 {expression, value} 를 반환한다.",
        tags=["math", "계산", "수식", "calculator"],
        examples=["(3+4)*12", '{"expression": "2**10"}'],
    ),
    AgentSkill(
        id="stats",
        name="기초 통계",
        description="data.numbers 배열의 합/평균/최소/최대/중앙값을 계산한다.",
        tags=["stats", "통계", "평균"],
        examples=['{"numbers": [1, 2, 3, 4]}'],
        input_modes=["application/json"],
        output_modes=["application/json"],
    ),
]


def create_app(port: int = DEFAULT_AGENT_PORTS[NAME]):
    s = get_settings()
    card = build_agent_card(
        name="Calculator Agent",
        description="LLM 없이 수식/통계를 계산하는 결정적 도구 에이전트",
        url=s.public_url(port),
        skills=SKILLS,
        api_key_required=bool(s.api_key),
    )
    return build_agent_app(card, CalculatorExecutor(), api_key=s.api_key or None)


if __name__ == "__main__":
    serve(create_app, DEFAULT_AGENT_PORTS[NAME])
