# A2A Lab — 분산 에이전트 오케스트레이션 학습 · PoC 키트

Azure OpenAI **gpt-6 luna** 배포와 **A2A(Agent2Agent) 프로토콜**(a2a-sdk 1.4, 프로토콜 1.0)로
"여러 곳에 흩어져 실행 중인 에이전트를 **발견 → 실행 → 결과 수집 → 조합**"하는 방법을 배우고 직접 확인하는 프로젝트입니다.
학습용이지만 PoC → 서비스로 이어질 수 있게 인증, 컨테이너, CI, 계층형 구성, 관측(trace)까지 들어 있습니다.

> **결론부터 (판별 결과)**
> 분산 에이전트는 **Agent Card(`/.well-known/agent-card.json`)만 열려 있으면** 언어/프레임워크/위치와 상관없이 가져다 쓸 수 있습니다.
> 실제로 쓸 수 있는지는 `python -m a2a_lab.cli probe <URL>`에 들어 있는 **10단계 체크리스트(C1~C10)**로 판별합니다.
> 이 저장소에서 실제로 걸렸던 함정 6가지(307 리다이렉트, 버전 헤더, localhost 광고 URL, 타임아웃 등)와 해결법은
> [docs/02_분산에이전트_사용_판별가이드.md](docs/02_분산에이전트_사용_판별가이드.md)에 있습니다.

```
                         ┌──────────────── Orchestrator (9100) ────────────────┐
  사용자/대시보드 ──REST──▶│ Registry(카드 수집) → Planner(LLM/규칙) → Engine(DAG) │──A2A(/a2a/)──▶ 상위 오케스트레이터
                         └──────┬─────────┬──────────┬──────────┬──────────┬────┘
                          A2A JSON-RPC / SSE (HTTP)  │          │          │
                       ┌────────▼──┐ ┌────▼─────┐ ┌──▼───────┐ ┌▼─────────┐ ┌▼──────────┐
                       │Researcher │ │ Writer   │ │ Reviewer │ │Translator│ │Calculator │
                       │  9101 LLM │ │ 9102 LLM │ │ 9103 LLM │ │ 9104 LLM │ │ 9105 비LLM│
                       └───────────┘ └──────────┘ └──────────┘ └──────────┘ └───────────┘
                         각자 독립 프로세스/컨테이너 · Azure gpt-6 luna (또는 Mock)
```

## 1. 5분 시작

**Windows (PowerShell/cmd)** — 자세한 순서는 [docs/06 Windows 검증 가이드](docs/06_Windows_검증가이드.md)

```powershell
scripts\windows\setup.cmd     # .venv + 패키지 + .env
scripts\windows\verify.cmd    # 단위·통합 테스트 + 자가 진단(원리/오케스트레이션/내 에이전트 붙이기 17항목)
scripts\windows\start.cmd     # 에이전트 5개 + 오케스트레이터 → http://127.0.0.1:9100
```

**macOS / Linux**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # Azure 값을 넣으면 gpt-6 luna, 비워두면 MockLLM(오프라인)

python -m a2a_lab.launcher      # 에이전트 5개 + 오케스트레이터를 각각 별도 프로세스로 기동
# → 브라우저: http://127.0.0.1:9100   (대시보드)
```

다른 터미널에서:

```bash
python -m a2a_lab.cli agents                                   # 발견된 에이전트/스킬
python -m a2a_lab.cli probe --all                              # 전체 에이전트 사용 가능 여부 판별
python -m a2a_lab.cli call calculator "(3+4)*12" -v            # 단일 호출 (이벤트 스트림 표시)
python -m a2a_lab.cli run "A2A 소개 글을 작성하고 영어로 번역해줘"  # 계획 → 병렬/순차 실행 → 결과
python -m a2a_lab.cli run "사내 문서 요약 에이전트 도입 제안서" --mode review_loop
python -m a2a_lab.cli llm "안녕?"                               # Azure gpt-6 luna 연결 확인
python -m a2a_lab.selfcheck                                    # 한 번에 자가 진단 (직접 프로세스를 띄웠다 내림)
```

컨테이너로 "진짜 분산" 재현: `docker compose up --build` → http://localhost:9100

## 2. 학습 경로

| 단계 | 무엇을 배우나 | 실행 |
|---|---|---|
| 0 | A2A 핵심 개념 (Card / Task / Message / Part / Artifact / 상태) | [docs/01](docs/01_A2A_핵심개념.md) |
| 1 | **발견**: 카드로 능력 파악 | `python examples/01_discover_agent_card.py` |
| 2 | **와이어 포맷**: SDK 없이 HTTP/JSON-RPC/SSE/REST 로 호출 | `python examples/02_raw_protocol.py` |
| 3 | **실행·수집**: `RemoteAgent.send()` → `AgentResult(text, data, state)` | `python examples/03_sdk_client_streaming.py` |
| 4 | **Multi-turn**: `input-required` → 같은 task_id 로 재개 | `python examples/04_multi_turn_input_required.py` |
| 5 | **오케스트레이션 패턴**: 순차/병렬/라우팅/리뷰 루프/LLM 플래너 | `python examples/05_orchestration_patterns.py` · [docs/03](docs/03_오케스트레이션_패턴.md) |
| 6 | **내 에이전트 만들기** → 판별 → 레지스트리에 동적 추가 | `python examples/06_build_your_own_agent.py` |
| 7 | **계층형**: 오케스트레이터 자체를 A2A 에이전트로 호출 | `python examples/07_hierarchical_orchestrator.py` |
| 8 | **판별**: 원격 에이전트를 실제로 쓸 수 있는가 | 대시보드 ③탭 · `cli probe` · [docs/02](docs/02_분산에이전트_사용_판별가이드.md) |
| 9 | **Azure gpt-6 luna** 연동 | [docs/04](docs/04_Azure_gpt6_luna_연동.md) |
| 10 | **PoC → 서비스** 로드맵 | [docs/05](docs/05_PoC에서_서비스까지.md) |
| 11 | **내 에이전트 붙이기**: 템플릿 → 판별 → 실행 중인 오케스트레이터에 등록 | `templates/my_agent.py` · `cli attach` · [docs/06](docs/06_Windows_검증가이드.md) |

대시보드(http://127.0.0.1:9100)에서는:
① 목표를 넣고 워크플로 실행 → 스텝 상태와 SSE 트레이스를 실시간으로 확인
② 에이전트를 직접 호출 (text + DataPart JSON, multi-turn task_id 이어가기), 카드 원문 보기
③ URL 을 넣고 사용 가능 여부 판별 (C1~C10)

## 3. 테스트

```bash
python -m pytest                    # 27개: 포트 없이 in-process(ASGI)로 전체 검증, Mock LLM
python -m pytest -m integration     # 실제 프로세스/TCP 포트로 기동해서 검증 + probe 를 계약 테스트로 사용
TEST_LLM_PROVIDER=azure python -m pytest -m azure -s   # 실제 Azure gpt-6 luna 호출 (.env 필요)
python -m a2a_lab.selfcheck         # 실제 프로세스로 A(원리)·B(오케스트레이션)·C(내 에이전트) 17항목 진단
```

CI 는 Ubuntu 와 **Windows**(`scripts\windows\setup.cmd` → `verify.cmd`) 양쪽에서 돌아갑니다.

## 4. 구조

```
a2a_lab/
  config.py              환경변수(.env) 설정, 포트 배치
  llm.py                 AzureLLM(gpt-6 luna: chat/responses) · MockLLM · JSON 추출
  common/
    executor.py          SkillAgentExecutor: Task 생명주기 표준화 (working→artifact→completed/failed/rejected/input-required)
    server.py            Agent Card 생성, JSON-RPC+REST 라우트, API Key 미들웨어, /healthz, 0.3 호환
  agents/                researcher · writer · reviewer(JSON 결과) · translator(multi-turn) · calculator(비LLM)
  orchestrator/
    client.py            RemoteAgent: 발견→실행→수집, AgentResult
    registry.py          여러 URL 의 카드 수집/색인, 스킬 매칭
    engine.py            Plan/Step DAG, 템플릿({{steps.x.data.y}}), 병렬, 재시도, 스킵, 트레이스
    planner.py           LLMPlanner(검증 + 자가수정 + 폴백) / RulePlanner
    patterns.py          sequential · parallel · route · review_loop · ask_and_answer
    probe.py             사용 가능 여부 판별기 C1~C10
    service.py           Orchestrator 파사드
    api.py               FastAPI(REST + SSE + 대시보드) + 자신을 A2A 에이전트로 /a2a/ 에 노출
  launcher.py            로컬 멀티 프로세스 기동
  selfcheck.py           원클릭 자가 진단 (A 원리 · B 오케스트레이션 · C 내 에이전트 붙이기)
  cli.py                 CLI
  testing.py             포트 없이 여러 에이전트를 라우팅하는 테스트용 transport
  web/index.html         대시보드
examples/                단계별 학습 스크립트 01~07
templates/my_agent.py    내 에이전트 템플릿 (복사해서 handle() 만 수정)
scripts/windows/         setup.cmd · verify.cmd · start.cmd
tests/                   unit / integration / azure
docs/                    개념 · 판별 가이드 · 패턴 · Azure 연동 · 서비스화
Dockerfile, docker-compose.yml, .github/workflows/ci.yml
```

## 5. 새 에이전트 추가 (요약)

```python
class MyExecutor(SkillAgentExecutor):
    agent_name = "my"
    async def handle(self, inp, progress):          # inp.text / inp.data(DataPart) / inp.history
        await progress("진행 중…")                   # → 호출자에게 SSE status_update 로 전달
        return AgentOutput(text="사람용 결과", data={"programmatic": 1})

card = build_agent_card(name="My Agent", description="...", url="http://host:port", skills=[AgentSkill(...)])
app  = build_agent_app(card, MyExecutor())        # uvicorn 으로 실행
```

바로 실행 가능한 템플릿은 `templates/my_agent.py` 입니다 (`python templates/my_agent.py --port 9106`). 붙이는 방법은 세 가지:

| 방법 | 명령 | 언제 |
|---|---|---|
| 실행 중인 오케스트레이터에 등록 | `python -m a2a_lab.cli attach http://127.0.0.1:9106` · 대시보드 ③ "판별 + 등록" · `POST /api/agents/attach` | 대시보드/REST 로 바로 써 보기 (판별 NOT_USABLE 이면 거부) |
| 기동 시 항상 포함 | `.env` 에 `A2A_EXTRA_AGENT_URLS=http://127.0.0.1:9106` | 기본 5개는 그대로 두고 추가 |
| CLI 1회성 | `python -m a2a_lab.cli call my_agent "hi" --with http://127.0.0.1:9106` | 빠른 시험 |

등록되면 플래너/라우터가 카드의 skills 를 읽고 다른 에이전트와 함께 계획에 넣습니다.
