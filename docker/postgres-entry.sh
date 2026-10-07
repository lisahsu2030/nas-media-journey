#!/bin/sh
set -eu
if [ "$(id -u)" = 0 ]; then
  mkdir -p /run/nas-app-data
  chown "${NAS_APP_UID:-10001}:${NAS_APP_GID:-10001}" /run/nas-app-data
  chmod 700 /run/nas-app-data
  mkdir -p /run/nas-credentials
  if [ ! -s /run/nas-credentials/password ]; then
    umask 077
    head -c 48 /dev/urandom | base64 > /run/nas-credentials/password
  fi
  chown "${NAS_APP_UID:-10001}:${NAS_APP_GID:-10001}" /run/nas-credentials/password
  chmod 400 /run/nas-credentials/password
fi
export POSTGRES_PASSWORD_FILE=/run/nas-credentials/password
exec docker-entrypoint.sh "$@"
