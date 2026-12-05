#!/bin/sh
# Admin-only recovery after a kernel reboot. The caller must stop the old scheduler.
set -eu
lock=${AQ_BEAT_LOCK_FILE:-/run/aq-custody/beat.lock}
[ -f "$lock" ] && [ ! -L "$lock" ] && [ "$(stat -c %h "$lock")" = 1 ] || exit 1
exec 9<"$lock"
flock -xn 9 || { echo 'Beat lock is still held.' >&2; exit 1; }
identity="$(cat /proc/sys/kernel/random/boot_id):$(stat -Lc '%d:%i:%u' /proc/self/fd/9)"
psql -X --set=ON_ERROR_STOP=1 -U "${POSTGRES_USER:-postgres}" -d "${POSTGRES_DB:?}" \
  -v db="$POSTGRES_DB" -v instance="${AQ_INSTANCE_ID:?}" -v lock="$identity" <<'SQL'
BEGIN;
SELECT current_setting('airquality.s07_instance',true) = :'instance'
   AND current_setting('airquality.beat_mode',true) IN ('host','compose','shared')
   AND substr(current_setting('airquality.beat_lock',true),37) = substr(:'lock',37)
   AND pg_try_advisory_xact_lock(1095840852,1) IS TRUE AS admitted \gset
\if :admitted
ALTER DATABASE :"db" SET airquality.beat_lock TO :'lock';
\else
DO $$ BEGIN RAISE EXCEPTION 'Restore the registered instance and original idle lock'; END $$;
\endif
COMMIT;
SQL
