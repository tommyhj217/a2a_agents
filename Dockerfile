# 하나의 이미지로 모든 에이전트/오케스트레이터를 실행 (CMD 의 모듈만 바꿔서 사용)
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 OTEL_INSTRUMENTATION_A2A_SDK_ENABLED=false A2A_HOST=0.0.0.0
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY a2a_lab ./a2a_lab
RUN useradd -m app && chown -R app /app
USER app
# 예: docker run -e PORT=9101 image python -m a2a_lab.agents.researcher
CMD ["python", "-m", "a2a_lab.orchestrator.api"]
