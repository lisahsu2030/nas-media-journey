ARG PYTHON_BASE=public.ecr.aws/docker/library/python:3.12-slim
FROM ${PYTHON_BASE}
ARG APP_UID=10001
ARG APP_GID=10001
WORKDIR /srv/nas
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/*
COPY updater /opt/nas-updater/updater
COPY VERSION.json VERSION.json
COPY app app
COPY static static
RUN chmod -R a+rX /srv/nas/app /srv/nas/static && groupadd --gid ${APP_GID} nas && useradd --uid ${APP_UID} --gid nas --create-home nas && mkdir /srv/nas/data /srv/nas/media && chown nas:nas /srv/nas/data && chmod 700 /srv/nas/data
# 启动器只用于更新与初始化，网站子进程始终降权。
USER 0:0
ENV NAS_APP_UID=${APP_UID} NAS_APP_GID=${APP_GID} NAS_PROGRAM=/program NAS_UPDATES=/updates PYTHONPATH=/opt/nas-updater PYTHONDONTWRITEBYTECODE=1
ARG RELEASE_VERSION
ARG RUNTIME_HASH
RUN printf "%s" "$RUNTIME_HASH" > /opt/nas-updater/runtime
LABEL org.opencontainers.image.source="https://github.com/lisahsu2030/nas-media-journey"
LABEL org.opencontainers.image.version=${RELEASE_VERSION} io.nas-media.runtime=${RUNTIME_HASH}
ENV NAS_HOST=0.0.0.0 NAS_PORT=8787 NAS_DATA=/srv/nas/data NAS_MEDIA=/srv/nas/media NAS_REQUIRE_NONROOT=1 NAS_REQUIRE_POSTGRES=1
EXPOSE 8787
CMD ["python", "-m", "updater.supervisor"]
