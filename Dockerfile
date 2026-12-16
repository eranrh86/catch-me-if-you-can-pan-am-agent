# Docker Hub's official image through ECR Public: no Docker Hub rate limits in CodeBuild
FROM public.ecr.aws/docker/library/python:3.12-slim

RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
RUN chmod -R a+rX /app  # files copied from a laptop may be owner-only

ENV PYTHONUNBUFFERED=1 LLM_MODE=bedrock
USER app
EXPOSE 8000
# ddtrace-run: APM, LLM Observability and AI Guard (DD_AI_GUARD_ENABLED) all load at startup
CMD ["ddtrace-run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
