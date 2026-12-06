#!/usr/bin/env python3
"""Run isolated PostgreSQL/Redis identity and Beat regression tests on Linux.

From the backend checkout, in the project virtual environment::

    python scripts/verify_runtime_identity.py --pgbin /path/to/postgresql/bin

Use --pglib for portable PG libraries (if needed), --redis-server to override
PATH, and --backend to test a separate source snapshot. This starts its own
loopback services in a temporary directory, never uses existing credentials
or instances, and stops its services on exit. This is not a Windows or Compose test.
"""

import argparse
import concurrent.futures
import contextlib
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
from psycopg import sql
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError


def listen_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class OwnServices:
    def __init__(self, path, pgbin, pglib, redis_server, cleanup, *, apppass=None):
        self.path, self.pgbin, self.redis_server, self.cleanup = path, pgbin, redis_server, cleanup
        self.pgport = listen_port()
        self.pgpass = secrets.token_hex(24)
        self.apppass = apppass or secrets.token_hex(24)
        self.pglib = pglib
        env = os.environ.copy()
        if pglib:
            env["LD_LIBRARY_PATH"] = os.pathsep.join(
                filter(None, [str(pglib), env.get("LD_LIBRARY_PATH")])
            )
        self.env = env
        pgdata, sockpath = path / "pg", path / "socket"
        sockpath.mkdir(mode=0o700)
        pwfile = path / "pw"
        pwfile.touch(mode=0o600)
        pwfile.write_text(self.pgpass + "\n")
        try:
            self.pg_run(
                "initdb",
                "-U",
                "postgres",
                "--auth=scram-sha-256",
                f"--pwfile={pwfile}",
                "--no-locale",
                "--encoding=UTF8",
                "-D",
                pgdata,
            )
        finally:
            pwfile.unlink()
        self.cleanup.callback(
            self.pg_run, "pg_ctl", "stop", "-D", pgdata, "-m", "fast", "-w", "-t", "10"
        )
        self.pg_run(
            "pg_ctl",
            "start",
            "-D",
            pgdata,
            "-l",
            path / "postgres.log",
            "-w",
            "-t",
            "10",
            "-o",
            f"-h 127.0.0.1 -p {self.pgport} -k {sockpath}",
        )
        with self.pg() as pg:
            version, data, port = pg.execute(
                "SELECT version(),current_setting('data_directory'),inet_server_port()"
            ).fetchone()
            assert (data, port) == (str(pgdata), self.pgport)
            pg.execute(
                sql.SQL("CREATE ROLE probe_app LOGIN PASSWORD {} ").format(
                    sql.Literal(self.apppass)
                )
            )
        print(f"fixture: {version.split(',')[0]}, isolated tcp/{self.pgport}")

    def pg_run(self, cmd, *args):
        result = subprocess.run(
            [self.pgbin / cmd, *args],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=25,
        )
        if result.returncode:
            raise RuntimeError(f"owned PG {cmd} returned {result.returncode}: {result.stdout}")

    def pg(self, database="postgres", admin=True):
        return psycopg.connect(
            host="127.0.0.1",
            port=self.pgport,
            dbname=database,
            user="postgres" if admin else "probe_app",
            password=self.pgpass if admin else self.apppass,
            autocommit=True,
            connect_timeout=3,
        )

    def database(self, name):
        with self.pg() as pg:
            pg.execute(sql.SQL("CREATE DATABASE {} OWNER probe_app").format(sql.Identifier(name)))

    def redis(self, name, *, reuse_url=None):
        path = self.path / name
        if reuse_url is None:
            path.mkdir(mode=0o700)
            password, port = secrets.token_hex(24), listen_port()
        else:
            # This is used only after stopping our verified Redis; same data dir and TCP endpoint.
            assert path.is_dir()
            endpoint = urlsplit(reuse_url)
            assert endpoint.hostname == "127.0.0.1" and endpoint.port and endpoint.password
            password, port = endpoint.password, endpoint.port
        conf = path / "server.conf"
        conf.touch(mode=0o600)
        conf.write_text(
            f"bind 127.0.0.1\nprotected-mode yes\nport {port}\nrequirepass {password}\n"
            f'dir "{path}"\nsave ""\nappendonly yes\n'
        )
        with (path / "redis.log").open("w") as log:
            process = subprocess.Popen(
                [self.redis_server, conf], stdout=log, stderr=subprocess.STDOUT
            )

        def stop():
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(9)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(4)

        self.cleanup.callback(stop)
        url = f"redis://:{password}@127.0.0.1:{port}/0"
        client = Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1)
        self.cleanup.callback(client.close)
        for _ in range(70):
            if process.poll() is not None:
                raise RuntimeError("owned Redis exited while starting")
            try:
                metadata = client.info("server")
                assert (metadata["process_id"], metadata["tcp_port"]) == (process.pid, port)
                conf.unlink()
                return url, client
            except RedisConnectionError:
                time.sleep(0.05)
        raise RuntimeError("owned Redis did not become ready")

    def values(self, name, url, instance="probe-portable"):
        return dict(
            POSTGRES_HOST="127.0.0.1",
            POSTGRES_PORT=str(self.pgport),
            POSTGRES_DB=name,
            POSTGRES_USER="probe_app",
            POSTGRES_PASSWORD=self.apppass,
            CELERY_BROKER_URL=url,
            AQ_INSTANCE_ID=instance,
            DJANGO_SECRET_KEY=secrets.token_urlsafe(40),
            CNEMC_MODE="off",
        )


def expect(exc, message, fn):
    try:
        fn()
    except exc as error:
        assert message in str(error), f"expected {message!r}, got {error!r}"
    else:
        raise AssertionError(f"expected refusal {message!r}")


def registered(fx, name):
    with fx.pg(name) as pg:
        if pg.execute("SELECT to_regclass('public.aq_runtime_identity')").fetchone() == (None,):
            return None
        return pg.execute(
            "SELECT instance,pair,bound,legacy,epoch,publisher,pending_server,pending_target "
            "FROM public.aq_runtime_identity"
        ).fetchone()


def no_migration():
    raise AssertionError("must not migrate the unconfirmed target")


def init_tests(fx, run):
    from config import instance_identity as impl
    from runtime_files import StartupError

    def init(v, migrate=lambda: None, explicit=True, *, recover=False):
        return impl.initialize(v, False, explicit, lambda _pair: migrate(), recover_pending=recover)

    def fail_claim_write():
        eval_ = Redis.eval

        def fail(self, script, keys, *args):
            if script == impl._CLAIM and args[-1] == "set":
                raise RedisConnectionError("intentional failure before Redis claim")
            return eval_(self, script, keys, *args)

        return patch.object(Redis, "eval", fail)

    def fault_after_pg(redis_set_succeeds=False):
        name = f"partial_{int(redis_set_succeeds)}"
        fx.database(name)
        url, r = fx.redis(name)
        v = fx.values(name, url)
        EVAL = Redis.eval

        def fail_set(self, script, keys, *args):
            if script == impl._CLAIM and args[-1] == "set":
                if redis_set_succeeds:
                    assert EVAL(self, script, keys, *args) == 1
                raise RedisConnectionError("intentional test fault at Redis claim acknowledgement")
            return EVAL(self, script, keys, *args)

        with patch.object(Redis, "eval", fail_set):
            expect(StartupError, "Redis unavailable", lambda: init(v, no_migration))
        row = registered(fx, name)
        assert not row[2] and ((r.get(impl.PAIR_KEY) == row[1].encode()) == redis_set_succeeds)
        expect(
            StartupError, "explicit_init_required", lambda: init(v, no_migration, explicit=False)
        )
        v_wrong = v | {"AQ_INSTANCE_ID": "different-instance"}
        expect(StartupError, "wrong registered instance", lambda: init(v_wrong, no_migration))
        init(v)
        checked = registered(fx, name)
        assert checked[:4] == (v["AQ_INSTANCE_ID"], row[1], True, False)
        assert r.mget(impl.BROKER_MARKER, impl.PAIR_KEY) == [
            checked[0].encode(),
            checked[1].encode(),
        ]

    run("DB committed; Redis claim never executed; same pair re-enters", fault_after_pg)
    run("Redis applied claim; reply lost; same pair re-enters", lambda: fault_after_pg(True))

    def retry_migrate_and_compete():
        name = "concurrent"
        fx.database(name)
        url, r = fx.redis(name)
        v = fx.values(name, url)
        entered, release = threading.Event(), threading.Event()

        def fail_migrate():
            entered.set()
            assert release.wait(5)
            raise RuntimeError("intentional migration interruption")

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(init, v, fail_migrate)
            try:
                assert entered.wait(5)
                expect(StartupError, "instance_busy", lambda: init(v, no_migration))
            finally:
                release.set()
            expect(RuntimeError, "intentional migration", lambda: first.result(timeout=6))
        previous = registered(fx, name)
        assert previous[2] and r.get(impl.PAIR_KEY) == previous[1].encode()
        seen = []
        init(v, lambda: seen.append(1), explicit=False)
        assert seen == [1] and registered(fx, name) == previous

    run(
        "simultaneous init exclusion and post-bind migration failure re-entry",
        retry_migrate_and_compete,
    )

    def reject_wrong_nonempty_and_cross_pair():
        url1, r1 = fx.redis("wrong1")
        url2, r2 = fx.redis("wrong2")
        for name in ("wrong_db", "cross_a", "cross_b"):
            fx.database(name)
        with fx.pg("wrong_db", admin=False) as pg:
            pg.execute("CREATE TABLE foreign_data (n int)")
            pg.execute("INSERT INTO foreign_data VALUES (42)")
        expect(
            StartupError,
            "database_not_empty",
            lambda: init(fx.values("wrong_db", url1), no_migration),
        )
        assert registered(fx, "wrong_db") is None and not r1.dbsize()
        with Redis.from_url(url1.replace("/0", "/7")) as other_db:
            other_db.set("sentinel", "untouched")
            expect(
                StartupError,
                "broker_identity",
                lambda: init(fx.values("cross_a", url1), no_migration),
            )
            assert other_db.get("sentinel") == b"untouched" and not r1.dbsize()
            assert registered(fx, "cross_a") is None
            other_db.delete("sentinel")
        a, b = fx.values("cross_a", url1), fx.values("cross_b", url2)
        init(a)
        init(b)
        previous = registered(fx, "cross_a"), registered(fx, "cross_b")
        assert previous[0][1] != previous[1][1]
        wrong = a | {"CELERY_BROKER_URL": url2}
        with impl.database(wrong, False) as pg:
            expect(StartupError, "broker_pair_mismatch", lambda: impl.broker_ready(wrong, db=pg))
        expect(StartupError, "broker_identity", lambda: init(wrong, no_migration))
        assert previous == (registered(fx, "cross_a"), registered(fx, "cross_b"))
        assert (r1.get(impl.PAIR_KEY), r2.get(impl.PAIR_KEY)) == (
            previous[0][1].encode(),
            previous[1][1].encode(),
        )

    run(
        "wrong nonempty PostgreSQL, Redis DB 7 foreign data, cross-pair same instance name",
        reject_wrong_nonempty_and_cross_pair,
    )

    def check_legacy():
        name = "legacy"
        fx.database(name)
        url, r = fx.redis(name)
        v = fx.values(name, url)
        with fx.pg(name) as pg:
            # Authentic v1.0.1 registration uses a separate PostgreSQL administrator.
            pg.execute("ALTER DATABASE legacy SET airquality.s07_instance TO 'probe-portable'")
            pg.execute("ALTER DATABASE legacy SET airquality.beat_mode TO 'shared'")
        with fx.pg(name, admin=False) as pg:
            pg.execute("CREATE TABLE old_business (n int)")
            pg.execute("INSERT INTO old_business VALUES (42)")
        r.mset({impl.BROKER_MARKER: v["AQ_INSTANCE_ID"], "old_queue_sentinel": "old-content"})
        expect(StartupError, "legacy_upgrade_required", lambda: init(v, no_migration))
        assert registered(fx, name) is None and r.get(impl.PAIR_KEY) is None
        expect(
            psycopg.errors.InsufficientPrivilege,
            "permission denied",
            lambda: impl.retire_legacy(v, "probe_app", fx.apppass),
        )
        with fx.pg(name, admin=False) as pg:
            assert pg.execute("SELECT current_setting('airquality.beat_mode',true)").fetchone() == (
                "shared",
            )
            expect(
                StartupError,
                "legacy_upgrade_requires_offline_database",
                lambda: impl.retire_legacy(v, "postgres", fx.pgpass),
            )
        impl.retire_legacy(v, "postgres", fx.pgpass)
        expect(
            StartupError, "explicit_init_required", lambda: init(v, no_migration, explicit=False)
        )
        with fail_claim_write():
            expect(StartupError, "Redis unavailable", lambda: init(v, no_migration))
        pending = registered(fx, name)
        assert pending[2:4] == (False, True)
        expect(
            StartupError,
            "recovery_requires_unfinished_new_instance",
            lambda: init(v, no_migration, recover=True),
        )
        assert registered(fx, name) == pending and r.get("old_queue_sentinel") == b"old-content"
        init(v)
        assert (
            registered(fx, name)[2:4] == (True, True)
            and r.get("old_queue_sentinel") == b"old-content"
        )
        with fx.pg(name, admin=False) as pg:
            assert pg.execute("TABLE old_business").fetchone() == (42,)
            assert pg.execute("SELECT current_setting('airquality.beat_mode',true)").fetchone() == (
                "fenced",
            )

    run("legacy identity upgrade preserves old business and queue sentinel", check_legacy)

    def legacy_wrong_empty_broker():
        name = "legacy_wrong"
        fx.database(name)
        old_url, old_r = fx.redis("legacy_original")
        wrong_url, wrong_r = fx.redis("legacy_wrong")
        with fx.pg(name) as pg:
            pg.execute(
                "ALTER DATABASE legacy_wrong SET airquality.s07_instance TO 'probe-portable'"
            )
            pg.execute("ALTER DATABASE legacy_wrong SET airquality.beat_mode TO 'shared'")
        with fx.pg(name, admin=False) as pg:
            pg.execute("CREATE TABLE old_business (n int)")
        old_r.mset({impl.BROKER_MARKER: "probe-portable", "old_queue_sentinel": "old-content"})
        v = fx.values(name, wrong_url)
        expect(
            StartupError,
            "legacy_broker_identity",
            lambda: impl.retire_legacy(v, "postgres", fx.pgpass),
        )
        assert not wrong_r.dbsize() and registered(fx, name) is None
        with fx.pg(name) as pg:
            assert pg.execute("SELECT current_setting('airquality.beat_mode',true)").fetchone() == (
                "shared",
            )
        orig = v | {"CELERY_BROKER_URL": old_url}
        impl.retire_legacy(orig, "postgres", fx.pgpass)
        expect(StartupError, "broker_identity", lambda: init(v, no_migration))
        assert not wrong_r.dbsize() and registered(fx, name) is None
        init(orig)
        assert old_r.get("old_queue_sentinel") == b"old-content" and registered(fx, name)[2:4] == (
            True,
            True,
        )

    run(
        "wrong empty broker must not replace a legacy registered live queue",
        legacy_wrong_empty_broker,
    )

    def partial_claim_wrong_empty_broker():
        name = "redis_change"
        fx.database(name)
        url_a, r_a = fx.redis("redis_original")
        url_b, r_b = fx.redis("redis_change")
        v = fx.values(name, url_a)
        EVAL = Redis.eval

        def applied_no_reply(self, script, keys, *args):
            if script == impl._CLAIM and args[-1] == "set":
                assert EVAL(self, script, keys, *args) == 1
                raise RedisConnectionError("intentional reply loss")
            return EVAL(self, script, keys, *args)

        with patch.object(Redis, "eval", applied_no_reply):
            expect(StartupError, "Redis unavailable", lambda: init(v, no_migration))
        row = registered(fx, name)
        assert not row[2] and r_a.get(impl.PAIR_KEY) == row[1].encode() and not r_b.dbsize()
        try:
            init(v | {"CELERY_BROKER_URL": url_b})
        except StartupError as error:
            assert "broker" in str(error)
        else:
            new = registered(fx, name)
            assert new[2] and r_a.get(impl.PAIR_KEY) == r_b.get(impl.PAIR_KEY) == row[1].encode()
            with impl.database(v, False) as pg:
                impl.broker_ready(v, db=pg)
                impl.broker_ready(v | {"CELERY_BROKER_URL": url_b}, db=pg)
            raise AssertionError(
                "two separate Redis processes hold the same pair; read-only admission accepts both"
            )
        assert registered(fx, name) == row and not r_b.dbsize()
        expect(
            StartupError,
            "recovery_requires_original_pristine_endpoint",
            lambda: init(v, no_migration, recover=True),
        )
        assert registered(fx, name) == row and r_a.get(impl.PAIR_KEY) == row[1].encode()
        init(v)
        checked = registered(fx, name)
        assert checked[:4] == (v["AQ_INSTANCE_ID"], row[1], True, False)
        with impl.database(v, False) as pg:
            impl.broker_ready(v, db=pg)
            expect(
                StartupError,
                "broker_identity",
                lambda: impl.broker_ready(v | {"CELERY_BROKER_URL": url_b}, db=pg),
            )

    run(
        "reply loss must not let same pending pair claim a second empty server",
        partial_claim_wrong_empty_broker,
    )

    def recover_empty_after_redis_restart():
        name = "pending_recovery"
        fx.database(name)
        url, r = fx.redis(name)
        stale_url, stale = fx.redis("pending_wrong_target")
        v = fx.values(name, url)
        initial_run_id = r.info("server")["run_id"]
        wrong = v | {"CELERY_BROKER_URL": stale_url}
        expect(
            StartupError,
            "recovery_requires_unfinished_new_instance",
            lambda: init(v, no_migration, recover=True),
        )
        assert registered(fx, name) is None and not r.dbsize()
        with fail_claim_write():
            expect(StartupError, "Redis unavailable", lambda: init(v, no_migration))
        pending = registered(fx, name)
        assert pending[:7] == (v["AQ_INSTANCE_ID"], pending[1], False, False, 0, "", initial_run_id)
        assert not r.dbsize()

        # Real graceful restart using the same address, credentials and AOF data dir.
        r.shutdown()
        assert fx.redis(name, reuse_url=url)[0] == url
        restarted_run_id = r.info("server")["run_id"]
        assert restarted_run_id != initial_run_id and not r.dbsize()
        expect(StartupError, "broker_identity", lambda: init(v, no_migration))
        expect(
            StartupError,
            "explicit_init_required",
            lambda: init(v, no_migration, explicit=False, recover=True),
        )
        expect(
            StartupError,
            "recovery_requires_original_pristine_endpoint",
            lambda: init(wrong, no_migration, recover=True),
        )
        assert not stale.dbsize() and registered(fx, name) == pending
        with Redis.from_url(url.replace("/0", "/7")) as other_db:
            other_db.set("sentinel", "untouched")
            expect(StartupError, "broker_identity", lambda: init(v, no_migration, recover=True))
            assert other_db.get("sentinel") == b"untouched" and not r.dbsize()
            assert registered(fx, name) == pending
            other_db.delete("sentinel")

        # Simulate the original forgotten broker reappearing, still carrying the old pair.
        stale.mset({impl.BROKER_MARKER: v["AQ_INSTANCE_ID"], impl.PAIR_KEY: pending[1]})
        stale.lpush("s03.collection", "old-queue-sentinel")
        calls = []
        init(v, lambda: calls.append("migration"), recover=True)
        fresh = registered(fx, name)
        assert fresh[0] == pending[0] and fresh[1] != pending[1]
        assert fresh[2:] == (True, False, 0, "", "", "") and calls == ["migration"]
        assert r.mget(impl.BROKER_MARKER, impl.PAIR_KEY) == [fresh[0].encode(), fresh[1].encode()]
        with impl.database(v, False) as pg:
            impl.broker_ready(v, db=pg)
            expect(StartupError, "broker_pair_mismatch", lambda: impl.broker_ready(wrong, db=pg))
        expect(StartupError, "broker_identity", lambda: init(wrong, no_migration))
        expect(
            StartupError,
            "recovery_requires_unfinished_new_instance",
            lambda: init(v, no_migration, recover=True),
        )
        assert registered(fx, name) == fresh and r.get(impl.PAIR_KEY) == fresh[1].encode()
        assert stale.get(impl.PAIR_KEY) == pending[1].encode()
        assert stale.lrange("s03.collection", 0, -1) == [b"old-queue-sentinel"]

    run(
        "restart an unclaimed Redis; explicit recovery invalidates only the old pair",
        recover_empty_after_redis_restart,
    )


def socket_web_test(fx, backend):
    """Only an unavailable socket is optional for explicit web-only mode."""
    from urllib.request import ProxyHandler, build_opener

    from config.instance_identity import broker_ready
    from runtime_files import StartupError, create_private

    name = "socket_web"
    fx.database(name)
    root = fx.path / "socket-native"
    root.mkdir(mode=0o700)
    sockdir = root / "rd"
    sockdir.mkdir(mode=0o700)
    sock = sockdir / "redis.sock"
    url = "redis+socket://" + str(sock)
    values = fx.values(name, url)
    conf = root / "backend.env"
    port = listen_port()
    create_private(conf, "".join(f"{k}={v}\n" for k, v in values.items()) + f"WEB_PORT={port}\n")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("DJANGO_", "AQ_", "POSTGRES_", "REDIS_", "CELERY_", "PG"))
    }
    main = [sys.executable, str(backend.parent / "main.py"), "--env-file", str(conf)]

    @contextlib.contextmanager
    def redis_socket(*options):
        proc = subprocess.Popen(
            [
                fx.redis_server,
                "--port",
                "0",
                "--bind",
                "127.0.0.1",
                "--unixsocket",
                str(sock),
                "--unixsocketperm",
                "700",
                "--dir",
                str(sockdir),
                "--save",
                "",
                "--appendonly",
                "no",
                *options,
            ],
            cwd=sockdir,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(80):
                assert proc.poll() is None
                if sock.is_socket():
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("private Redis socket not ready")
            yield
        finally:
            proc.terminate()
            proc.wait(timeout=10)
        assert not sock.exists()

    def cli(*args):
        return subprocess.run([*main, *args], env=env, capture_output=True, timeout=60)

    with redis_socket():
        expect(
            StartupError, "broker_identity", lambda: broker_ready(values, allow_unavailable=True)
        )
        init = cli("init", "--claim-empty")
        assert init.returncode == 0, init.stderr.decode()[-350:]

    with redis_socket("--requirepass", secrets.token_urlsafe(27)):
        expect(
            StartupError,
            "Redis authentication failed",
            lambda: broker_ready(values, allow_unavailable=True),
        )
    with redis_socket("--port", str(listen_port())):
        expect(
            StartupError,
            "broker_not_socket_only",
            lambda: broker_ready(values, allow_unavailable=True),
        )

    for action in ("check", "worker", "beat"):
        status = cli(action)
        assert status.returncode != 0 and b"broker_socket_missing" in status.stderr, (
            action,
            status.returncode,
            status.stderr.decode()[-220:],
        )
    with (root / "web.log").open("wb") as log:
        proc = subprocess.Popen(
            [*main, "web"], env=env, cwd=backend.parent, stdout=log, stderr=subprocess.STDOUT
        )
        try:
            http = build_opener(ProxyHandler({}))
            for _ in range(100):
                assert proc.poll() is None
                try:
                    with http.open(f"http://127.0.0.1:{port}/health/ready/", timeout=0.5) as reply:
                        if reply.status == 200 and b'"pg": "ok"' in reply.read():
                            break
                except OSError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("native web not healthy without its Redis socket")
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            proc.wait(timeout=30)
        assert proc.returncode == 0


def beat_tests(fx, run):
    import django
    from config import instance_identity as identity

    url, r = fx.redis("beat")
    dbname = "beat"
    fx.database(dbname)
    values = fx.values(dbname, url)
    os.environ.update(values | {"DJANGO_SETTINGS_MODULE": "config.settings"})
    django.setup()
    from config import beat_guard
    from config.beat_guard import BeatGuardError, BeatLeaseLost
    from config.celery import app
    from config.instance_setup import prepare
    from config.scheduler import ObservedScheduler
    from django_celery_beat.models import IntervalSchedule, PeriodicTask
    from kombu.utils.json import loads

    def reject_redirected_orm():
        from django.core.management import call_command
        from django.db import connection, connections
        from runtime_files import StartupError

        second_dir = fx.path / "other-cluster"
        second_dir.mkdir(mode=0o700)
        second = OwnServices(
            second_dir, fx.pgbin, fx.pglib, fx.redis_server, fx.cleanup, apppass=fx.apppass
        )
        second.database(dbname)  # Identical role, password, database and instance name.
        try:
            with patch.dict(connection.settings_dict, PORT=str(second.pgport)):
                expect(
                    StartupError,
                    "database_not_registered",
                    lambda: prepare(
                        values, socket_only=False, collect_static=False, claim_empty=True
                    ),
                )
                assert registered(fx, dbname)[2] and registered(second, dbname) is None
                with second.pg(dbname) as wrong:
                    assert identity.pristine(wrong)  # even django_migrations was never created
                other_url, _ = second.redis("separate-redis")
                other = second.values(dbname, other_url)
                identity.initialize(other, False, True, lambda pair: None)
                assert registered(second, dbname)[1] != registered(fx, dbname)[1]
                connections.close_all()
                expect(
                    StartupError,
                    "database_pair_mismatch",
                    lambda: call_command("migrate", interactive=False, verbosity=0),
                )
                assert connection.connection is None
                with second.pg(dbname) as wrong:
                    assert wrong.execute("SELECT to_regclass('django_migrations')").fetchone() == (
                        None,
                    )
        finally:
            connections.close_all()

    run(
        "same-name clusters: migrations/reconnect cannot use a different physical PG connection",
        reject_redirected_orm,
    )
    with open(os.devnull, "w") as devnull, contextlib.redirect_stdout(devnull):
        prepare(values, socket_only=False, collect_static=False, claim_empty=True)
    queue = "s03.collection"
    period = IntervalSchedule.objects.create(every=3600, period=IntervalSchedule.SECONDS)

    def task(tag):
        return PeriodicTask.objects.create(
            name=tag, task="collection.reconcile_due", interval=period, queue=queue
        )

    def send(scheduler, target):
        # Scheduler.apply_async is the production path called by tick, then the actual Kombu
        # route and GuardedProducer._put hook enqueue into a real Redis list.
        scheduler.apply_async(scheduler.schedule[target.name], producer=scheduler.producer)

    def messages():
        return [loads(row)["headers"] for row in r.lrange(queue, 0, -1)]

    def kill_lock(scheduler):
        with fx.pg(dbname) as pg:
            assert pg.execute(
                "SELECT pg_terminate_backend(%s,3000)", (scheduler.lease.pid,)
            ).fetchone() == (True,)

    def close(*entries):
        for item in entries:
            if item:
                item.lease.active = False
                item.close()
                item.connection.release()

    def stale_real_queue():
        target = task("old-queue")
        old = ObservedScheduler(app=app)
        new = None
        expected_enqueue = old.lease.enqueue

        def interleave(*args):
            nonlocal new
            kill_lock(old)
            new = ObservedScheduler(app=app)
            return expected_enqueue(*args)

        try:
            expect(BeatGuardError, "beat_database_busy", lambda: ObservedScheduler(app=app))
            with patch.object(old.lease, "enqueue", interleave):
                expect(BeatLeaseLost, "beat_publish_fence_lost", lambda: send(old, target))
            assert not messages()
            expect(
                BeatGuardError,
                "beat_broker_identity_or_newer_fence",
                lambda: try_old_activate(old, new),
            )
            send(new, target)
            assert [(m["periodic_task_name"], m["aq_beat_publisher"]) for m in messages()] == [
                (target.name, new.lease.publisher)
            ]
            close(old)
            old = None
            assert r.get(identity.FENCE_KEY) == new.lease.fence.encode()
        finally:
            close(old, new)
            r.delete(queue)

    def try_old_activate(old, new):
        # This test bypasses only the earlier PG check, modelling an old actor paused
        # just before Redis EVAL; the real Redis compare-and-set must still refuse it.
        with patch.object(old.lease, "verify", lambda: None):
            old.lease.activate(new.producer.channel)

    run(
        "real producer route rejects old token after PG death and successor activation",
        stale_real_queue,
    )

    def orm_handoff():
        target = task("old-orm")
        old = ObservedScheduler(app=app)
        new = None
        proceed = old.lease.verify
        sched_entry = old.schedule[target.name]
        old._schedule[target.name] = next(sched_entry)
        old._schedule[target.name].total_run_count = 333
        old._dirty.add(target.name)

        def interleave():
            nonlocal new
            proceed()
            kill_lock(old)
            new = ObservedScheduler(app=app)
            send(new, target)
            assert PeriodicTask.objects.get(pk=target.pk).total_run_count == 1

        try:
            with patch.object(old.lease, "verify", interleave):
                expect(BeatLeaseLost, "beat_schedule_fence_lost", old.sync)
            assert PeriodicTask.objects.get(pk=target.pk).total_run_count == 1
            assert [m["periodic_task_name"] for m in messages()] == [target.name]
        finally:
            close(old, new)
            r.delete(queue)

    run(
        "old ORM writer paused after PG verify cannot overwrite successor bookkeeping",
        orm_handoff,
    )

    def incomplete_redis_acl():
        target = task("acl-incomplete")
        old = ObservedScheduler(app=app)
        password = secrets.token_hex(25)
        assert r.execute_command(
            "ACL", "SETUSER", "no-slot-write", "reset", "on", ">" + password, "~*", "+@all", "-hset"
        )
        options = dict(
            r.connection_pool.connection_kwargs, username="no-slot-write", password=password
        )
        from redis import ConnectionPool

        restricted = Redis(connection_pool=ConnectionPool(**options))
        original = Redis.eval

        def restricted_publish(client, script, keys, *args):
            return original(
                restricted if script == beat_guard._ENQUEUE else client, script, keys, *args
            )

        try:
            before = r.lrange(queue, 0, -1), r.hgetall("airquality:runtime:slots")
            with patch.object(Redis, "eval", restricted_publish):
                expect(BeatLeaseLost, "beat_broker_acl_denied", lambda: send(old, target))
            assert (r.lrange(queue, 0, -1), r.hgetall("airquality:runtime:slots")) == before
            assert PeriodicTask.objects.get(pk=target.pk).total_run_count == 0
        finally:
            close(old)
            restricted.connection_pool.disconnect()
            r.execute_command("ACL", "DELUSER", "no-slot-write")

    run(
        "real partially authorized Redis user cannot enqueue without writing its deduplication slot",
        incomplete_redis_acl,
    )

    def reply_loss_no_duplicate():
        target = task("lost-reply")
        old = ObservedScheduler(app=app)
        new = None
        EVAL = Redis.eval
        replays = []

        def inject_after_queue_write(self, script, keys, *args):
            result = EVAL(self, script, keys, *args)
            if script == beat_guard._ENQUEUE:
                assert result == 1
                raise RedisConnectionError("intentional test fault after real LPUSH and HSET")
            return result

        def remember(self, script, keys, *args):
            result = EVAL(self, script, keys, *args)
            if script == beat_guard._ENQUEUE:
                replays.append(result)
            return result

        try:
            with patch.object(Redis, "eval", inject_after_queue_write):
                expect(BeatLeaseLost, "beat_delivery_unknown", lambda: send(old, target))
            first = messages()
            assert len(first) == 1 and PeriodicTask.objects.get(pk=target.pk).total_run_count == 0
            kill_lock(old)
            new = ObservedScheduler(app=app)
            with patch.object(Redis, "eval", remember):
                send(new, target)
            assert replays == [2] and first == messages()
            assert PeriodicTask.objects.get(pk=target.pk).total_run_count == 1
        finally:
            close(old, new)
            r.delete(queue)

    run(
        "real queue accepts once despite acknowledgement loss and successor replay",
        reply_loss_no_duplicate,
    )

    def reject_redirected_broker():
        from kombu import Producer
        from kombu.exceptions import OperationalError
        from samples.tasks import process_fixture

        wrong_name = "alternate_web_queue"
        fx.database(wrong_name)
        other_url, other = fx.redis(wrong_name)
        identity.initialize(fx.values(wrong_name, other_url), False, True, lambda pair: None)
        assert other.get(identity.BROKER_MARKER) == r.get(identity.BROKER_MARKER)
        assert other.get(identity.PAIR_KEY) != r.get(identity.PAIR_KEY)
        # Both endpoints accept the application's real credential, as in a bad failover.
        original, alternate = urlsplit(url), urlsplit(other_url)
        other.execute_command("ACL", "SETUSER", "default", ">" + original.password)
        wrong_env = dict(os.environ, CELERY_BROKER_URL=other_url, AQ_REQUIRE_REGISTERED_DB="1")
        wrong_env.pop("AQ_EXPECTED_PAIR", None)
        entry = subprocess.run(
            [
                sys.executable,
                "-m",
                "config.instance_setup",
                "web",
                sys.executable,
                "-c",
                'raise AssertionError("wrong broker admitted")',
            ],
            cwd=Path(identity.__file__).resolve().parents[1],
            env=wrong_env,
            capture_output=True,
            timeout=15,
        )
        assert entry.returncode != 0 and b"broker_pair_mismatch" in entry.stderr, entry.stderr[
            -200:
        ]
        real_resolver = socket.getaddrinfo
        route_to = original.port

        def resolve(host, port, *args, **kwargs):
            if host == original.hostname and int(port) == original.port:
                port = route_to
            return real_resolver(host, port, *args, **kwargs)

        # Default Celery producer uses Kombu's global PooledConnection, not the
        # explicit producer below. Verify a real send via that separate path.
        with patch.object(socket, "getaddrinfo", resolve):
            route_to = alternate.port

            def pooled_send():
                identifier = uuid4().hex
                process_fixture.apply_async(args=[identifier], task_id=identifier, retry=False)

            before = set(other.scan_iter())
            expect((RedisConnectionError, OperationalError), "broker_pair_mismatch", pooled_send)
            assert set(other.scan_iter()) == before and not other.llen("s01.fixture")
            route_to = original.port
            n = r.llen("s01.fixture")
            pooled_send()
            assert r.llen("s01.fixture") == n + 1
        queue = "s01.fixture"
        baseline, untouched = r.llen(queue), set(other.scan_iter())
        with patch.object(socket, "getaddrinfo", resolve), app.connection_for_write() as conn:
            producer = Producer(conn)

            def publish():
                identifier = uuid4().hex
                process_fixture.apply_async(
                    args=[identifier], task_id=identifier, producer=producer, retry=False
                )

            publish()
            assert r.llen(queue) == baseline + 1
            # Kombu has distinct pools for command/async polling channels. Force a
            # physical reconnect for *both*, not just its cached polling client.
            producer.channel.pool.disconnect()
            producer.channel.async_pool.disconnect()
            route_to = listen_port()  # actual unbound port: original service down
            try:
                publish()
            except (RedisConnectionError, OperationalError):
                pass
            else:
                raise AssertionError("unavailable broker accepted")
            route_to = alternate.port  # same hostname/credentials now go to the other real Redis
            expect((RedisConnectionError, OperationalError), "broker_pair_mismatch", publish)
            assert set(other.scan_iter()) == untouched and other.llen(queue) == 0
            route_to = original.port
            publish()
            assert r.llen(queue) == baseline + 2

    run(
        "web startup and producer reconnection reject reachable wrong Redis, recover on original",
        reject_redirected_broker,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--backend", type=Path, default=Path(__file__).resolve().parents[1] / "backend"
    )
    parser.add_argument("--pgbin", type=Path, required=True)
    parser.add_argument("--pglib", type=Path)
    parser.add_argument("--redis-server", default="redis-server")
    args = parser.parse_args()
    if not __debug__:
        parser.error("assertions are mandatory; run without -O")
    if sys.platform != "linux" or os.geteuid() == 0:
        parser.error("run as an unprivileged user on Linux/WSL")
    if not (args.backend / "config/instance_identity.py").is_file():
        parser.error("--backend must point at the source backend directory")
    if not all(os.access(args.pgbin / name, os.X_OK) for name in ("initdb", "pg_ctl", "postgres")):
        parser.error("--pgbin must contain executable initdb, pg_ctl, and postgres")
    if args.pglib and not args.pglib.is_dir():
        parser.error("--pglib must be a directory")
    redis_server = shutil.which(args.redis_server)
    if not redis_server:
        parser.error("redis-server not found; supply --redis-server")
    sys.path.insert(0, str(args.backend.resolve()))

    def stop_on_term(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_on_term)
    os.environ.pop("DJANGO_SETTINGS_MODULE", None)
    for key in list(os.environ):
        if key.startswith(("PG", "AQ_", "POSTGRES_", "CELERY_", "REDIS_", "CNEMC_")):
            del os.environ[key]
    results = []

    def run(label, fn):
        try:
            fn()
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            results.append(False)
            print(f"FAIL {label}", flush=True)
            traceback.print_exc()
        else:
            results.append(True)
            print(f"PASS {label}", flush=True)

    with (
        tempfile.TemporaryDirectory(prefix="aq-id-fence-owned-") as temp,
        contextlib.ExitStack() as cleanup,
    ):
        fx = OwnServices(
            Path(temp),
            args.pgbin.resolve(),
            args.pglib.resolve() if args.pglib else None,
            os.path.abspath(redis_server),
            cleanup,
        )
        init_tests(fx, run)
        run(
            "native web with Redis socket down; other roles, auth, wrong identity and non-socket-only denied",
            lambda: socket_web_test(fx, args.backend.resolve()),
        )
        beat_tests(fx, run)
    print(f"SUMMARY pass={sum(results)} fail={len(results) - sum(results)}", flush=True)
    return not all(results)


if __name__ == "__main__":
    sys.exit(main())
