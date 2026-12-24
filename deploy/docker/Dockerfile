# ARG 이미지: `--target api`(API 서버·마이그레이션) / `--target eval`(일회성 평가 Job). 빌드 컨텍스트는 저장소 루트.
#   docker build -f deploy/docker/Dockerfile --target api  -t arg-api:dev .
#   docker build -f deploy/docker/Dockerfile --target eval -t arg-eval:dev .
# 파이썬 의존성은 requirements.lock(고정 버전)으로만 설치한다. 기본 이미지는 태그로 고정했으며, 운영에서는 다이제스트(@sha256:...)로 바꿔 고정한다.
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 DEEPEVAL_TELEMETRY_OPT_OUT=YES
# Debian security updates released after the base tag was built (#152). No new packages are installed.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock ./
RUN pip install -r requirements.lock
COPY pyproject.toml alembic.ini LICENSE NOTICE ./
COPY arg ./arg
COPY migrations ./migrations
COPY policies ./policies
RUN pip install --no-deps . && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin arg
USER 10001

FROM base AS api
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=2)"
# 마이그레이션은 별도 단계(`alembic upgrade head`)로 실행한다. 서버 시작 시 자동 실행하지 않는다.
CMD ["uvicorn", "arg.api.app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS eval
# 읽기 전용 루트 파일시스템에서 쓸 수 있도록 출력 위치를 /tmp 로 둔다(매니페스트의 emptyDir 마운트).
ENV ARG_OUT_DIR=/tmp/arg-out HOME=/tmp
# 평가 입력(라벨 집합 labels.json, 프롬프트 prompts/, 합성 케이스)을 이미지에 포함한다(#77). 클러스터 Job 은 이 경로를 ARG_DATA_DIR 로 쓴다.
# 프롬프트·라벨을 바꾸려면 이미지를 다시 빌드한다(프롬프트 레지스트리 #57 이 생기면 API 가 전달하는 방식으로 대체). 외부 데이터(data/external, data/real*)는 .dockerignore 로 제외된다.
COPY --chown=10001:10001 data/ci /opt/arg-data
ENV ARG_DATA_DIR=/opt/arg-data
ENTRYPOINT ["python", "-m", "arg.job_entry"]
