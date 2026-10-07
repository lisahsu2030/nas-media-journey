ARG PYTHON_BASE=public.ecr.aws/docker/library/python:3.12-slim
FROM ${PYTHON_BASE}
ARG APP_UID=10001
ARG APP_GID=10001
WORKDIR /srv/nas
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY static static
RUN chmod -R a+rX /srv/nas/app /srv/nas/static && groupadd --gid ${APP_GID} nas && useradd --uid ${APP_UID} --gid nas --create-home nas && mkdir /srv/nas/data /srv/nas/media && chown nas:nas /srv/nas/data && chmod 700 /srv/nas/data
USER ${APP_UID}:${APP_GID}
ENV NAS_HOST=0.0.0.0 NAS_PORT=8787 NAS_DATA=/srv/nas/data NAS_MEDIA=/srv/nas/media NAS_REQUIRE_NONROOT=1 NAS_REQUIRE_POSTGRES=1
EXPOSE 8787
CMD ["python", "-m", "app.boot"]
