# Executed by the official PostgreSQL initializer. Password stays in stdin, never argv.
psql -v ON_ERROR_STOP=1 --username postgres --dbname nas <<EOSQL
CREATE ROLE nas_app LOGIN PASSWORD '$POSTGRES_PASSWORD';
ALTER DATABASE nas OWNER TO nas_app;
ALTER SCHEMA public OWNER TO nas_app;
EOSQL
