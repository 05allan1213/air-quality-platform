"""Database-session ownership plus a monotonic fence on the actual Redis queue."""

import os
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from redis.exceptions import RedisError
from runtime_files import StartupError

from .host_config import BROKER_MARKER
from .instance_identity import (
    FENCE_KEY,
    LOCK_KEY,
    LOCK_NAMESPACE,
    PAIR_KEY,
    connect,
    registration,
    verify_owner,
)

SCHEDULER = "config.scheduler:ObservedScheduler"
# Child stderr can include driver secrets. Propagate only these stable admission errors.
BEAT_EXITS = {
    71: "beat_database_busy",
    72: "beat_broker_identity_or_newer_fence",
    73: "beat_database_lease_lost",
    74: "beat_publish_fence_lost",
    75: "beat_delivery_unknown",
    76: "beat_broker_acl_denied",
}
PG_OVERRIDES = {"PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"}


class BeatGuardError(RuntimeError):
    pass


class BeatLeaseLost(BaseException):
    """Cross Celery's catch-and-continue boundary without retrying a stale send."""


class LockSession(psycopg.Connection):
    def wait(self, gen, interval=0.1, timeout=None):
        return super().wait(gen, interval=interval, timeout=3 if timeout is None else timeout)


def require(condition, code):
    if not condition:
        raise BeatGuardError(code)


def lock_identity(info):
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    require(re.fullmatch(r"[0-9a-f-]{36}", boot), "beat_kernel_unknown")
    return f"{boot}:{info.st_dev}:{info.st_ino}:{info.st_uid}"


# Fixed-width decimal strings compare lexicographically without Lua's 53-bit number limit.
_ACTIVATE = """
if redis.call('GET',KEYS[1]) ~= ARGV[1] or redis.call('GET',KEYS[2]) ~= ARGV[2] then return 0 end
local prev = redis.call('GET',KEYS[3]); if prev and prev >= ARGV[3] then return 0 end
redis.call('SET',KEYS[3],ARGV[3]); return 1
"""
_ENQUEUE = """
if redis.call('GET',KEYS[1]) ~= ARGV[1] or redis.call('GET',KEYS[2]) ~= ARGV[2]
  or redis.call('GET',KEYS[3]) ~= ARGV[3] then return 0 end
if redis.call('HGET',KEYS[4],ARGV[4]) == ARGV[5] then return 2 end
-- Redis scripts are atomic but do not roll back earlier writes on a command error.
-- HGET above proves hash-or-absent. Check both writes under the actual Redis 7 ACL
-- before touching the queue; an invalid list type also fails before any write.
if not redis.acl_check_cmd('LPUSH',KEYS[5],ARGV[6]) or not redis.acl_check_cmd('HSET',KEYS[4],ARGV[4],ARGV[5]) then return -1 end
redis.call('LPUSH',KEYS[5],ARGV[6]); redis.call('HSET',KEYS[4],ARGV[4],ARGV[5]); return 1
"""


class BeatLease:
    def __init__(self):
        from django.conf import settings

        self.queues = {settings.CELERY_TASK_DEFAULT_QUEUE} | {
            route["queue"] for route in settings.CELERY_TASK_ROUTES.values()
        }
        self.instance = os.environ.get("AQ_INSTANCE_ID", "")
        self.publisher = os.environ.get("AQ_BEAT_PUBLISHER_ID", uuid4().hex)
        require(
            re.fullmatch(r"[a-z0-9][a-z0-9-]{7,62}", self.instance)
            and re.fullmatch(r"[a-f0-9]{32}", self.publisher),
            "beat_identity",
        )
        require(not PG_OVERRIDES.intersection(os.environ), "beat_pg_override")
        self.db = None
        self.active = False
        try:
            self.db = connect(
                os.environ,
                writable=True,
                application_name=f"aq-beat-{self.publisher}",
                connection_class=LockSession,
            )
            verify_owner(self.db, os.environ, os.environ["POSTGRES_HOST"].startswith("/"))
            row = registration(self.db, os.environ)
            require(row and row[2], "beat_database_identity")
            self.pair = row[1]
            require(
                not os.environ.get("AQ_EXPECTED_PAIR")
                or self.pair == os.environ["AQ_EXPECTED_PAIR"],
                "beat_database_identity",
            )
            require(
                self.db.execute(
                    "SELECT pg_try_advisory_lock(%s,%s)", (LOCK_NAMESPACE, LOCK_KEY)
                ).fetchone()
                == (True,),
                "beat_database_busy",
            )
            self.epoch, self.pid = self.db.execute(
                "UPDATE public.aq_runtime_identity SET epoch=epoch+1, publisher=%s WHERE singleton AND pair=%s RETURNING epoch, pg_backend_pid()",
                (self.publisher, self.pair),
            ).fetchone()
            self.fence = f"{self.epoch:020d}:{self.publisher}"
            self.active = True
        except BaseException as exc:
            self.close()
            if isinstance(exc, (StartupError, psycopg.Error)):
                raise BeatGuardError("beat_database_unavailable_or_unregistered") from None
            raise

    def verify(self):
        if self.active:
            try:
                row = self.db.execute(
                    """SELECT pg_backend_pid(), EXISTS (SELECT FROM pg_locks WHERE
                locktype='advisory' AND pid=pg_backend_pid() AND granted AND classid=%s::oid AND objid=%s::oid AND objsubid=2
                AND mode='ExclusiveLock' AND database=(SELECT oid FROM pg_database WHERE datname=current_database()))""",
                    (LOCK_NAMESPACE, LOCK_KEY),
                ).fetchone()
                if row == (self.pid, True):
                    return
            except psycopg.Error:
                pass
        self.active = False
        raise BeatLeaseLost("beat_database_lease_lost")

    def activate(self, channel):
        from kombu.transport.redis import Channel

        require(
            isinstance(channel, Channel)
            and not channel.global_keyprefix
            and channel.client.connection_pool.connection_kwargs.get("db", 0) == 0,
            "beat_broker_type",
        )
        self.verify()
        try:
            ok = channel.client.eval(
                _ACTIVATE,
                3,
                BROKER_MARKER,
                PAIR_KEY,
                FENCE_KEY,
                self.instance,
                self.pair,
                self.fence,
            )
        except RedisError:
            raise BeatGuardError("beat_broker_unavailable") from None
        require(ok == 1, "beat_broker_identity_or_newer_fence")

    def enqueue(self, channel, queue, message, slot):
        from kombu.utils.json import dumps

        # All supported periodic routes are direct, durable lists; refuse fanout/TTL semantics.
        if queue not in self.queues or queue in (channel._expires or {}):
            raise BeatLeaseLost("beat_queue_not_supported")
        key = channel._q_for_pri(queue, channel._get_message_priority(message, reverse=False))
        try:
            result = channel.client.eval(
                _ENQUEUE,
                5,
                BROKER_MARKER,
                PAIR_KEY,
                FENCE_KEY,
                "airquality:runtime:slots",
                key,
                self.instance,
                self.pair,
                self.fence,
                str(slot[0]),
                slot[1],
                dumps(message),
            )
        except RedisError:
            raise BeatLeaseLost("beat_delivery_unknown") from None
        if result == -1:
            self.active = False
            raise BeatLeaseLost("beat_broker_acl_denied")
        if result not in (1, 2):
            self.active = False
            raise BeatLeaseLost("beat_publish_fence_lost")

    @contextmanager
    def schedule_write(self):
        # The ORM uses a different connection. Serialize its mutations with epoch replacement.
        from django.db import connection, transaction

        self.verify()
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "SELECT epoch, publisher FROM public.aq_runtime_identity WHERE singleton FOR SHARE"
            )
            if cursor.fetchone() != (self.epoch, self.publisher):
                self.active = False
                raise BeatLeaseLost("beat_schedule_fence_lost")
            yield

    def close(self):
        self.active = False
        if self.db is not None:
            self.db.close()  # only this session can release its advisory lock. Never DEL the Redis fence.
            self.db = None
