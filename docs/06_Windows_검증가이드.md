# 06. Windows PC에서 확인하기 — 원리 · 오케스트레이션 · 내 에이전트 붙이기

이 문서는 Windows PC(PowerShell 또는 cmd)에서 이 저장소가 다음 세 가지를 실제로 하는지 직접 확인하는 순서입니다.

| 확인할 것 | 어떻게 확인되나 |
|---|---|
| **[A] A2A 원리** | 카드 발견 · 순수 JSON-RPC 호출 · 실행/수집 · SSE 스트리밍 · DataPart · multi-turn · 판별(C1~C10) |
| **[B] 오케스트레이션** | 순차 · 병렬 · 자동 계획 · 리뷰 루프 · 계층형(오케스트레이터도 A2A 에이전트) |
| **[C] 내 에이전트 붙이기** | `templates/my_agent.py` 기동 → 판별 → 실행 중인 오케스트레이터에 등록 → 호출 → 기존 에이전트와 워크플로 |

준비물: **Python 3.11 이상**(설치 시 "Add python.exe to PATH" 체크), Git. Azure 키는 없어도 됩니다(Mock LLM으로 동작).

---

## 1. 한 번에 확인 (5분)

PowerShell에서:

```powershell
git clone https://github.com/tommyhj217/a2a_agents.git
cd a2a_agents
git checkout claude/sleepy-einstein-rg3wmt     # 이 기능이 있는 브랜치 (main 에 합쳐진 뒤에는 생략)

scripts\windows\setup.cmd      # .venv 생성 + 패키지 설치 + .env 생성
scripts\windows\verify.cmd     # 단위 테스트 → 통합 테스트 → 자가 진단(selfcheck)
```

마지막에 이렇게 나오면 이 PC에서 세 가지가 모두 동작하는 것입니다.

```
결과: 17/17 통과   (9.0s)
✔ 이 PC 에서 A2A 원리 · 오케스트레이션 · 내 에이전트 붙이기가 모두 동작합니다.
ALL CHECKS PASSED
```

> `.cmd` 파일은 PowerShell 실행 정책(ExecutionPolicy)의 영향을 받지 않으므로 그대로 실행됩니다.
> 실제 Azure 모델로 확인하려면 `.env`에 `AZURE_OPENAI_*`를 채우고 `scripts\windows\verify.cmd --azure`.

---

## 2. 직접 손으로 해 보기 (터미널 3개)

가상환경 활성화가 막히면(`Activate.ps1` 실행 정책 오류) 활성화 대신 `.venv\Scripts\python.exe`를 직접 쓰면 됩니다. 아래는 그 방식입니다.

**터미널 ① — 에이전트 5개 + 오케스트레이터**

```powershell
scripts\windows\start.cmd
# 또는: .venv\Scripts\python.exe -m a2a_lab.launcher
```
브라우저에서 http://127.0.0.1:9100 (대시보드)

**터미널 ② — 내 에이전트 (템플릿)**

```powershell
.venv\Scripts\python.exe templates\my_agent.py            # http://127.0.0.1:9106
```

**터미널 ③ — 확인 명령**

```powershell
$py = ".venv\Scripts\python.exe"

# [A] 원리
& $py -m a2a_lab.cli agents                          # 발견: 카드 5개와 skills
& $py -m a2a_lab.cli call calculator "(3+4)*12" -v   # 실행/수집 + 스트리밍 이벤트
& $py -m a2a_lab.cli call translator "안녕하세요"      # input-required (어떤 언어로?)
#   → 출력된 task_id / context_id 로 이어서:
& $py -m a2a_lab.cli call translator "en" --task-id <task_id> --context-id <context_id>
& $py -m a2a_lab.cli probe --all                     # 판별 C1~C10

# [B] 오케스트레이션
& $py -m a2a_lab.cli run "A2A 소개 글을 작성하고 영어로 번역해줘"
& $py -m a2a_lab.cli run "사내 문서 요약 에이전트 도입 제안서" --mode review_loop

# [C] 내 에이전트
& $py -m a2a_lab.cli probe  http://127.0.0.1:9106    # 쓸 수 있는지 판별
& $py -m a2a_lab.cli attach http://127.0.0.1:9106    # 실행 중인 오케스트레이터(대시보드)에 등록
& $py -m a2a_lab.cli call my_agent "안녕 A2A" --with http://127.0.0.1:9106
```

`attach` 후 대시보드에서 **에이전트 재발견**을 누르지 않아도 목록에 `my_agent`가 보이고, ② 직접 호출 탭에서 부를 수 있습니다.
대시보드 ③ 탭의 **판별 + 등록** 버튼도 같은 일을 합니다.

PowerShell 예제 스크립트도 그대로 돌아갑니다: `& $py examples\01_discover_agent_card.py` … `07_hierarchical_orchestrator.py`.

---

## 3. 내 에이전트 만들기

1. `templates\my_agent.py`를 복사합니다(예: `my_summary.py`).
2. `handle()` 안의 로직과 카드의 `name` / `description` / `skills`를 바꿉니다.
   - 플래너와 라우터는 **카드의 skills 설명과 tags**를 보고 에이전트를 고르므로, 여기를 구체적으로 쓸수록 잘 선택됩니다.
   - 결과는 `text`(사람용)와 `data`(다른 스텝이 `{{steps.<id>.data.<key>}}`로 쓰는 값)로 돌려줍니다.
   - 되물어야 하면 `AgentOutput(needs_input="질문")`, 잘못된 입력이면 `raise InputError("이유")`.
   - LLM이 필요하면 `from a2a_lab.llm import get_llm` → `await get_llm().complete(system, user)`.
3. `--port`를 겹치지 않게 주고 실행: `& $py my_summary.py --port 9107 --name summary`
4. `probe` → `attach`로 붙입니다.

**오케스트레이터를 시작할 때부터 항상 붙이고 싶다면** `.env`에 추가합니다.

```
A2A_EXTRA_AGENT_URLS=http://127.0.0.1:9106,http://127.0.0.1:9107
```

다른 언어/프레임워크로 만든 에이전트도 **A2A 1.0 카드 + JSON-RPC**만 지키면 같은 방법(`probe` → `attach`)으로 붙습니다.

---

## 4. 다른 PC의 에이전트 붙이기 (진짜 분산)

에이전트를 띄우는 PC(B)에서:

```powershell
$env:A2A_HOST = "0.0.0.0"                                  # 외부 접속 허용
$env:A2A_PUBLIC_BASE = "http://192.168.0.20:9106"          # 카드에 광고할 '밖에서 보이는' 주소 (B의 IP)
.venv\Scripts\python.exe templates\my_agent.py

# 관리자 PowerShell 에서 방화벽 열기 (한 번만)
New-NetFirewallRule -DisplayName "A2A my_agent 9106" -Direction Inbound -Protocol TCP -LocalPort 9106 -Action Allow
```

오케스트레이터 PC(A)에서: `& $py -m a2a_lab.cli attach http://192.168.0.20:9106`

`A2A_PUBLIC_BASE`를 빼면 카드에 `127.0.0.1`이 광고되어 판별 **C4(광고 URL)** 에서 걸립니다. 이것이 실제로 가장 흔한 함정입니다([docs/02](02_분산에이전트_사용_판별가이드.md)).

---

## 5. 문제 해결

| 증상 | 원인 / 해결 |
|---|---|
| `포트 … 충돌` / 에이전트가 ✘ | 이전 실행이 남아 있음: `netstat -ano \| findstr :9101` → `taskkill /PID <PID> /F`. Hyper-V/WSL 예약 범위인지: `netsh interface ipv4 show excludedportrange protocol=tcp`. 점검만: `& $py -m a2a_lab.selfcheck --ports` |
| `Activate.ps1 … 실행할 수 없습니다` | 활성화 없이 `.venv\Scripts\python.exe` 사용, 또는 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `python` 이 Microsoft Store 를 엶 | python.org 설치본 사용, 또는 설정 > 앱 실행 별칭에서 python 끄기 |
| 한글/기호가 깨짐 | Windows Terminal 사용 권장. 출력이 깨져도 프로그램은 멈추지 않도록 처리되어 있음 |
| 첫 실행 때 방화벽 팝업 | 기본 `A2A_HOST=127.0.0.1`(이 PC 안에서만)이라 허용하지 않아도 됨 |
| 자세한 오류가 보고 싶음 | `$env:SELFCHECK_DEBUG=1; & $py -m a2a_lab.selfcheck` |

이 저장소의 GitHub Actions는 **windows-latest**에서 `setup.cmd` → `verify.cmd`를 그대로 실행합니다. 위 1번 결과는 실제 Windows에서 확인된 경로입니다.
