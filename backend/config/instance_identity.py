"""Pair one owned PostgreSQL database with one entire, dedicated Redis server."""

import os
from contextlib import contextmanager
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
from psycopg import sql
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import AuthenticationError, RedisError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry
from runtime_files import StartupError, require

from .host_config import BROKER_MARKER, POSTGRES_MARKER, pg_options

PAIR_KEY = "airquality:runtime:pair"
FENCE_KEY = "airquality:runtime:beat"
LOCK_NAMESPACE, LOCK_KEY = 1095840852, 1  # share the v1.0.1 advisory-lock namespace
TABLE = "public.aq_runtime_identity"


def pg_target(v):
    return f"{v['POSTGRES_HOST']}:{v['POSTGRES_PORT']}/{v['POSTGRES_DB']}"


def redis_target(v):
    url = urlsplit(v["CELERY_BROKER_URL"])
    return f"{url.hostname}:{url.port or 6379}/0" if url.hostname else "private Unix socket"


def connect(
    values, *, writable=False, application_name="air-quality", connection_class=psycopg.Connection
):
    try:
        return connection_class.connect(
            dbname=values["POSTGRES_DB"],
            user=values["POSTGRES_USER"],
            password=values["POSTGRES_PASSWORD"],
            host=values["POSTGRES_HOST"],
            port=values["POSTGRES_PORT"],
            application_name=application_name,
            **pg_options(values),
            autocommit=True,
            options="-c search_path=pg_catalog,public -c statement_timeout=5000 -c lock_timeout=1500"
            + ("" if writable else " -c default_transaction_read_only=on"),
        )
    except psycopg.Error:
        raise StartupError(
            f"PostgreSQL connection/authentication failed at {pg_target(values)}; check service, credentials and TLS"
        ) from None


def verify_owner(db, values, socket_only):
    row = db.execute("""SELECT current_database(), current_user, inet_server_addr() IS NULL,
        datdba=r.oid, datistemplate OR datname='postgres',
        rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
        OR EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid)
        FROM pg_roles r JOIN pg_database d ON d.datname=current_database() WHERE r.rolname=current_user""").fetchone()
    require(
        row == (values["POSTGRES_DB"], values["POSTGRES_USER"], socket_only, True, False, False),
        "database_identity: use a dedicated database owned by a restricted login with no role memberships",
    )


def registration(db, values):
    if db.execute("SELECT to_regclass('public.aq_runtime_identity')").fetchone()[0] is None:
        return None
    row = db.execute(
        "SELECT instance, pair, bound, legacy FROM public.aq_runtime_identity WHERE singleton"
    ).fetchone()
    require(
        row and row[0] == values["AQ_INSTANCE_ID"], "database_identity: wrong registered instance"
    )
    return row


def admitted_pair(db, values, socket_only):
    verify_owner(db, values, socket_only)
    row = registration(db, values)
    if values.get("AQ_S08_FIXTURE_SCHEDULE") == "1" and row is None:
        require(
            db.execute("SELECT current_setting(%s, true)", (POSTGRES_MARKER,)).fetchone()
            == (values["AQ_INSTANCE_ID"],),
            "fixture_database_identity",
        )
        pair = "legacy-web-fixture"
    else:
        require(row and row[2], "database_not_registered: check target or run explicit init")
        pair = row[1]
    require(
        not values.get("AQ_EXPECTED_PAIR") or pair == values["AQ_EXPECTED_PAIR"],
        "database_pair_mismatch: refusing another PostgreSQL destination",
    )
    return pair


def pin_orm_pair(pair):
    # Install only the value just read from the admitted PG session, never a user field.
    # Any later physical connection (including reconnects in child processes) validates it.
    from django.db import connections

    os.environ["AQ_EXPECTED_PAIR"] = pair
    connections.close_all()


def database(values, socket_only):
    db = connect(values)
    try:
        admitted_pair(db, values, socket_only)
        return db
    except BaseException:
        db.close()
        raise


class BrokerUnavailable(StartupError):
    pass


@contextmanager
def broker(values):
    url = values["CELERY_BROKER_URL"].replace("redis+socket://", "unix://", 1)
    timeout = int(values.get("REDIS_CONNECT_TIMEOUT", 3))
    try:
        with Redis.from_url(
            url, socket_timeout=timeout, socket_connect_timeout=timeout, retry=Retry(NoBackoff(), 0)
        ) as client:
            require(
                client.connection_pool.connection_kwargs.get("db", 0) == 0,
                "dedicated_broker_requires_DB_0",
            )
            if url.startswith("unix://"):
                require(client.info("server")["tcp_port"] == 0, "broker_not_socket_only")
            yield client
    except AuthenticationError:
        raise StartupError(
            f"Redis authentication failed at {redis_target(values)}; check username/password and ACL"
        ) from None
    except (RedisConnectionError, RedisTimeoutError):
        raise BrokerUnavailable(
            f"Redis unavailable at {redis_target(values)}; check service, TLS and ACL"
        ) from None
    except RedisError:
        raise StartupError(
            f"Redis unavailable at {redis_target(values)}; check service, TLS and ACL"
        ) from None


def broker_ready(values, *, db=None, allow_unavailable=False):
    try:
        with broker(values) as client:
            marker, pair = client.mget(BROKER_MARKER, PAIR_KEY)
            require(
                marker == values["AQ_INSTANCE_ID"].encode(),
                "broker_identity: wrong/unclaimed Redis; do not clear it",
            )
            if db is not None:
                row = registration(db, values)
                if row:
                    require(pair == row[1].encode(), "broker_pair_mismatch")
    except BrokerUnavailable:
        if not allow_unavailable:
            raise


# A matched legacy pair may be upgraded, but never attach an existing broker to a new DB.
# INFO keyspace covers every Redis logical DB. The read-only probe and final CAS share predicates.
_CLAIM = """
local marker = redis.call('GET', KEYS[1]); local pair = redis.call('GET', KEYS[2])
if marker == ARGV[1] and pair == ARGV[2] then return 1 end
if ARGV[3]=='bound' or redis.call('INFO','server'):match('run_id:(%x+)') ~= ARGV[4] then return 0 end
if ARGV[3]=='legacy' then
  if marker ~= ARGV[1] or pair then return 0 end
elseif marker or pair or redis.call('INFO','keyspace'):find('db%d+:') then return 0 end
if ARGV[5]=='set' then redis.call('MSET',KEYS[1],ARGV[1],KEYS[2],ARGV[2]) end
return 1
"""


def pristine(db):
    # OIDs below FirstNormalObjectId are reserved for bootstrap objects. Reject nonstandard
    # template content, user-defined schemas/types/functions/extensions and large objects too.
    return db.execute("""SELECT NOT EXISTS(SELECT FROM pg_depend WHERE objid >= 16384)
        AND NOT EXISTS(SELECT FROM pg_shdepend WHERE dbid=(SELECT oid FROM pg_database WHERE datname=current_database()) AND objid >= 16384)
        AND NOT EXISTS(SELECT FROM pg_largeobject_metadata)""").fetchone() == (True,)


def _old_identity(db):
    return db.execute(
        "SELECT current_setting(%s,true), current_setting('airquality.beat_mode',true)",
        (POSTGRES_MARKER,),
    ).fetchone()


def _exclusive(db):
    require(
        db.execute("SELECT pg_try_advisory_lock(%s,%s)", (LOCK_NAMESPACE, LOCK_KEY)).fetchone()
        == (True,),
        "instance_busy: stop this instance Beat or wait for its initializer",
    )


def retire_legacy(values, admin_user, admin_password):
    """Explicit, offline v1.0.1 transition. The admin secret never reaches Django or a child."""
    with connect(values) as app, broker(values) as client:
        verify_owner(app, values, values["POSTGRES_HOST"].startswith("/"))
        require(
            registration(app, values) is None, "already_registered: do not run a legacy upgrade"
        )
        old, mode = _old_identity(app)
        require(
            old == values["AQ_INSTANCE_ID"] and mode in {"shared", "host", "compose", "fenced"},
            "legacy_database_identity",
        )
        require(
            client.mget(BROKER_MARKER, PAIR_KEY) == [old.encode(), None], "legacy_broker_identity"
        )
        privileged = dict(values, POSTGRES_USER=admin_user, POSTGRES_PASSWORD=admin_password)
        with connect(privileged, writable=True) as db:
            _exclusive(db)
            # Both sessions must see the same dedicated database. Old sessions retain GUCs
            # loaded at connect time, so require an offline old installation, never kill clients.
            pid = app.execute("SELECT pg_backend_pid()").fetchone()[0]
            sessions = db.execute(
                "SELECT pid FROM pg_stat_activity WHERE datname=current_database() AND backend_type='client backend' AND pid<>pg_backend_pid()"
            ).fetchall()
            require(
                sessions == [(pid,)] and _old_identity(db) == (old, mode),
                "legacy_upgrade_requires_offline_database",
            )
            db.execute(
                sql.SQL("ALTER DATABASE {} SET airquality.beat_mode TO 'fenced'").format(
                    sql.Identifier(values["POSTGRES_DB"])
                )
            )


def initialize(values, socket_only, claim_empty, migrate, *, recover_pending=False):
    with connect(values, writable=True) as db:
        verify_owner(db, values, socket_only)
        _exclusive(db)
        row = registration(db, values)
        legacy = False
        if row:
            _, pair, bound, legacy = row
        else:
            old, mode = _old_identity(db)
            if old:
                require(old == values["AQ_INSTANCE_ID"], "legacy_database_identity")
                require(
                    mode == "fenced",
                    "legacy_upgrade_required: stop old processes, then run upgrade-v101 once as instructed",
                )
                legacy = True
            else:
                require(pristine(db), "database_not_empty: refusing to migrate unrelated objects")
            pair, bound = uuid4().hex, False
        require(
            bound or claim_empty,
            "explicit_init_required: confirm the dedicated endpoints, then init --claim-empty",
        )
        require(
            not recover_pending or (claim_empty and row and not bound and not legacy),
            "recovery_requires_unfinished_new_instance",
        )
        mode = "bound" if bound else "legacy" if legacy else "new"
        with broker(values) as client:
            # Pin the *actual* Redis process, not its mutable DNS address, before PG commits
            # anything. A lost Redis reply may resume at the already-matched pair, never
            # initialize a second empty server with the same pair.
            parsed = urlsplit(values["CELERY_BROKER_URL"])
            target = (
                f"{parsed.scheme}:{parsed.hostname}:{parsed.port or 6379}/0"
                if parsed.hostname
                else f"socket:{parsed.path}"
            )
            if bound:
                server = ""
            elif row:
                server, prior_target = db.execute(
                    "SELECT pending_server,pending_target FROM public.aq_runtime_identity WHERE singleton"
                ).fetchone()
                if recover_pending:
                    require(
                        prior_target == target
                        and client.mget(BROKER_MARKER, PAIR_KEY) == [None, None],
                        "recovery_requires_original_pristine_endpoint",
                    )
                    # No services or migrations have EVER been authorized for the pending DB.
                    # Invalidate the old pair before issuing a new one, even if an old Redis
                    # reply was lost. A stale broker can never be admitted by the new pair.
                    old_pair, pair, server = pair, uuid4().hex, client.info("server")["run_id"]
            else:
                server = client.info("server")["run_id"]
            args = [2, BROKER_MARKER, PAIR_KEY, values["AQ_INSTANCE_ID"], pair, mode, server]
            require(
                client.eval(_CLAIM, *args, "probe") == 1,
                "broker_identity: target is not the original or pristine dedicated Redis",
            )
            if row is None:
                with db.transaction():
                    db.execute("""CREATE TABLE public.aq_runtime_identity (
                        singleton boolean PRIMARY KEY CHECK(singleton), instance text NOT NULL,
                        pair text NOT NULL, bound boolean NOT NULL, legacy boolean NOT NULL, pending_server text NOT NULL, pending_target text NOT NULL,
                        epoch bigint NOT NULL DEFAULT 0, publisher text NOT NULL DEFAULT '')""")
                    db.execute(
                        "INSERT INTO public.aq_runtime_identity(singleton,instance,pair,bound,legacy,pending_server,pending_target) VALUES(true,%s,%s,false,%s,%s,%s)",
                        (values["AQ_INSTANCE_ID"], pair, legacy, server, target),
                    )
            elif recover_pending:
                require(
                    db.execute(
                        "UPDATE public.aq_runtime_identity SET pair=%s,pending_server=%s WHERE singleton AND NOT bound AND pair=%s",
                        (pair, server, old_pair),
                    ).rowcount
                    == 1,
                    "recovery_identity_changed",
                )
            require(client.eval(_CLAIM, *args, "set") == 1, "broker_changed_during_registration")
            if not bound:
                require(
                    db.execute(
                        "UPDATE public.aq_runtime_identity SET bound=true, pending_server='', pending_target='' WHERE singleton AND NOT bound AND pair=%s",
                        (pair,),
                    ).rowcount
                    == 1,
                    "registration_identity_changed",
                )
        migrate(pair)
