#!/bin/sh
# Executed by the PostgreSQL image only during initdb of a fresh volume.
set -eu
identity="$(cat /proc/sys/kernel/random/boot_id):$(stat -c '%d:%i:%u' /run/aq-custody/beat.lock)"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v db="$POSTGRES_DB" -v instance="$AQ_INSTANCE_ID" -v lock="$identity" <<'SQL'
BEGIN;
ALTER DATABASE :"db" SET airquality.s07_instance TO :'instance';
ALTER DATABASE :"db" SET airquality.beat_lock TO :'lock';
ALTER DATABASE :"db" SET airquality.beat_mode TO 'shared';
COMMIT;
SQL
