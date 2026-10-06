FROM python:3.12-slim
WORKDIR /srv/nas
COPY app app
COPY static static
RUN useradd --uid 10001 --create-home nas && mkdir /srv/nas/data /srv/nas/media && chown nas:nas /srv/nas/data
USER 10001:10001
ENV NAS_HOST=0.0.0.0 NAS_PORT=8787 NAS_DATA=/srv/nas/data NAS_MEDIA=/srv/nas/media
EXPOSE 8787
CMD ["python", "-m", "app.server"]
