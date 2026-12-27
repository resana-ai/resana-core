FROM postgres:17.12-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325
COPY deploy/production/core.sql /docker-entrypoint-initdb.d/01-core.sql
