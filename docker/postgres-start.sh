#!/bin/sh
# The fresh cluster and its dedicated lock directory form one installation.
set -eu
lock=/run/aq-custody/beat.lock
if [ ! -s "$PGDATA/PG_VERSION" ] && [ -z "$(ls -A /run/aq-custody)" ]; then
    chown root:root /run/aq-custody
    chmod 755 /run/aq-custody
    (umask 333; set -C; : > "$lock")
fi
[ -f "$lock" ] && [ ! -L "$lock" ] && [ "$(stat -c '%u:%a:%h' "$lock")" = '0:444:1' ] || {
    echo 'Restore the registered custody/beat.lock for this instance.' >&2; exit 1;
}
exec /usr/local/bin/docker-entrypoint.sh postgres
