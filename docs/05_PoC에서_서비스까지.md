# 05. PoC → 서비스 로드맵

이 저장소는 "학습용이지만 그대로 서비스로 키울 수 있는" 구조로 짜여 있습니다. 바꿔야 할 지점이 한 곳에 모여 있습니다.

## 현재 PoC 에서 이미 되어 있는 것

- 에이전트별 독립 프로세스/컨테이너 (`docker-compose.yml`), 헬스체크 `/healthz`
- 표준 A2A 1.0 + 0.3 호환, JSON-RPC + REST 동시 노출, SSE 스트리밍
- 공유 API Key 인증 + 카드에 securitySchemes 광고 (`A2A_API_KEY`)
- 레지스트리의 부분 실패 허용, 스텝 재시도/백오프/스킵, 상태 구분(rejected/failed/error)
- LLM 계획 검증 + 자가수정 + 폴백
- 전체 실행 트레이스(JSON) 와 실시간 SSE
- 오케스트레이터 자체를 A2A 에이전트로 노출 (계층형/팀 간 재사용)
- 테스트 3계층 (in-process / 실제 프로세스 / 실제 Azure) + CI 워크플로, probe 를 계약 테스트로 사용

## 단계별로 바꿀 것

### 1단계: 파일럿 (내부 사용자 소수)
| 항목 | PoC | 파일럿 | 바꿀 곳 |
|---|---|---|---|
| 배포 | compose | **Azure Container Apps** (에이전트별 앱, 내부 ingress) | Dockerfile 그대로 |
| LLM 인증 | API Key | **Managed Identity** | `llm.py` (docs/04 §4) |
| 에이전트 간 인증 | 공유 키 | **Entra ID OAuth2 client credentials** (카드에 `oauth2SecurityScheme`), 또는 APIM 앞단 | `common/server.py` 미들웨어, `client.py` http 헤더 |
| 비밀 | .env | **Key Vault** 참조 | 환경변수 이름 동일 |
| 디스커버리 | `A2A_AGENT_URLS` | 환경별 설정 / **Azure API Center** 등 카탈로그 | `registry.discover()` 입력 |
| 관측 | trace JSON | **OpenTelemetry** → Application Insights (`a2a.plugins.otel.OpenTelemetryPlugin`) | 서버/클라이언트 plugin 등록 |

### 2단계: 운영 (SLA)
- **Task 영속화**: `InMemoryTaskStore` → SDK 의 `DatabaseTaskStore`(SQLAlchemy, PostgreSQL). 재시작해도 `GetTask` 가능.
- **다중 레플리카**: 스트림 재구독/취소가 다른 레플리카로 가도 되도록 SDK 의 cluster `VersionedTaskStore` + event stream 구성, 또는 세션 어피니티.
- **긴 작업**: 동기 HTTP 대신 `returnImmediately` + **푸시 알림(webhook)** — 오케스트레이터가 연결을 붙잡지 않게.
- **실행 이력 저장**: `RunResult`(plan, steps, trace) 를 DB/Blob 에 저장 → 감사, 재현, 품질 분석.
- **동시성 제어**: 에이전트별 동시 호출 상한(semaphore), 서킷 브레이커, LLM 429 대응 큐.
- **비용**: `AgentResult.data.usage`(토큰) 를 스텝별로 집계 → 요청당 비용 대시보드.

### 3단계: 플랫폼화 (여러 팀이 에이전트를 기여)
- **카드 = 계약**: 카드 버전 관리, 스킬 입력/출력 스키마를 description 에 명시(또는 확장 필드), 하위호환 규칙.
- **온보딩 게이트**: 새 에이전트는 CI 에서 `probe` 가 USABLE 이어야 카탈로그 등록 (이 저장소의 integration 테스트 패턴).
- **거버넌스**: 플래너가 쓸 수 있는 에이전트 허용목록, 데이터 등급별 라우팅, 개인정보 마스킹 에이전트를 앞단에.
- **가드레일**: 입력/출력 콘텐츠 필터(Azure AI Content Safety), 프롬프트 인젝션 방어 — 다른 에이전트의 출력도 '신뢰하지 않는 입력'으로 취급.
- **평가**: 대표 목표 세트로 계획/결과 품질 회귀 테스트 (reviewer 패턴을 오프라인 평가기로 재사용).

## 결정 체크리스트 (서비스 전환 전에 답해야 할 것)

1. 에이전트별 소유 팀과 SLA 는? (장애 시 오케스트레이터 동작: 스킵 / 대체 에이전트 / 전체 실패)
2. 부작용 있는 에이전트가 있는가? (재시도·멱등성 설계)
3. 어떤 데이터가 어떤 에이전트로 흘러가도 되는가? (데이터 경계)
4. 정적 흐름으로 고정할 핵심 시나리오와 LLM 플래너에 맡길 범위는?
5. 응답 시간 목표 → 동기/스트리밍/비동기(푸시) 중 선택
