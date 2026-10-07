FROM public.ecr.aws/docker/library/postgres:17-alpine
COPY postgres-entry.sh /usr/local/bin/nas-postgres-entry
COPY postgres-init.sh /docker-entrypoint-initdb.d/01-nas.sh
RUN chmod 755 /usr/local/bin/nas-postgres-entry && chmod 644 /docker-entrypoint-initdb.d/01-nas.sh
ENTRYPOINT ["nas-postgres-entry"]
CMD ["postgres"]
