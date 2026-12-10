# 04. Azure OpenAI (gpt-6 luna) 연동

## 1. 설정

Azure 포털 → Azure OpenAI(또는 AI Foundry) 리소스 → **배포(Deployments)** 에서 gpt-6 luna 모델을 배포하고, 아래 값을 `.env` 에 넣습니다.

```dotenv
AZURE_OPENAI_ENDPOINT=https://<리소스명>.openai.azure.com
AZURE_OPENAI_API_KEY=<키>
AZURE_OPENAI_DEPLOYMENT=<배포 이름>          # 모델명이 아니라 '배포 이름' (예: gpt-6-luna)
AZURE_OPENAI_API_VERSION=2025-04-01-preview  # 리소스가 지원하는 버전
AZURE_OPENAI_API_STYLE=chat                  # chat(chat.completions) | responses(Responses API)
LLM_PROVIDER=auto                            # auto: 키 있으면 azure, 없으면 mock
```

확인:

```bash
python -m a2a_lab.cli llm "A2A 를 한 문장으로"         # provider: azure:<배포명> 이 나오면 연결 성공
TEST_LLM_PROVIDER=azure python -m pytest -m azure -s   # 실제 모델로 플래너/전체 실행 테스트
python -m a2a_lab.launcher                            # 이후 대시보드 상단 배지가 'LLM azure:…' 로 바뀜
```

## 2. 코드 위치

- `a2a_lab/llm.py: AzureLLM` — `AsyncAzureOpenAI` 로 호출. `json_mode=True` 면 `response_format={"type":"json_object"}`.
- 에이전트들은 `get_llm()` 만 사용하므로 **모델 교체/폴백/비용 추적을 이 한 파일에서** 처리할 수 있습니다.
- 에이전트별로 다른 배포를 쓰고 싶으면 각 에이전트 프로세스에 다른 `AZURE_OPENAI_DEPLOYMENT` 를 주면 됩니다
  (예: 플래너/리뷰어는 큰 모델, 번역은 작은 모델). A2A 로 분리돼 있어서 가능한 구성입니다.

## 3. 자주 나는 오류

| 증상 | 원인 | 조치 |
|---|---|---|
| `404 DeploymentNotFound` | 모델명을 넣음 / 배포 직후 | `AZURE_OPENAI_DEPLOYMENT` 에 배포 이름, 몇 분 대기 |
| `400 unsupported api-version` | 버전 불일치 | 리소스가 지원하는 `AZURE_OPENAI_API_VERSION` |
| `400 response_format` / `temperature` 미지원 | 모델/스타일 제약 | `AZURE_OPENAI_API_STYLE=responses` 시도, temperature 미지정(기본) |
| `429` | TPM/RPM 한도 | SDK 가 자동 재시도(max_retries=3). 병렬 fan-out 폭을 줄이거나 할당량 상향 |
| 플래너가 계속 폴백 | JSON 형식 위반 | 로그의 `planner attempt` 경고 확인, 카드 skills 설명 보강 |

## 4. 키 없이 인증 (서비스 권장)

키 대신 Managed Identity/Entra ID 를 쓰려면 `azure-identity` 를 설치하고 `AzureLLM` 생성부를 다음처럼 바꿉니다.

```python
from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider
token_provider = get_bearer_token_provider(DefaultAzureCredential(), "https://cognitiveservices.azure.com/.default")
AsyncAzureOpenAI(azure_endpoint=..., azure_ad_token_provider=token_provider, api_version=...)
```

컨테이너(ACA/AKS)에 관리 ID 를 붙이고 해당 OpenAI 리소스에 `Cognitive Services OpenAI User` 역할을 부여합니다.
