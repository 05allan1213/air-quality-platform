"""Validate the actual physical Redis session before Kombu may publish or consume.

Preserve Kombu's TCP/TLS/Unix transport selection, including its event-loop
connection subclass; hostnames are not themselves proof of queue ownership.
"""

import os

import psycopg
from celery.app.amqp import AMQP
from kombu import Connection
from kombu.connection import ConnectionPool, PooledConnection
from kombu.transport import redis as transport
from redis import UnixDomainSocketConnection
from redis._parsers.helpers import parse_info
from redis.exceptions import ConnectionError as RedisConnectionError
from runtime_files import StartupError

from .instance_identity import BROKER_MARKER, PAIR_KEY, admitted_pair, connect


class AdmittedChannel(transport.Channel):
    def _connparams(self, asynchronous=False):
        params = super()._connparams(asynchronous=asynchronous)
        base = params.get("connection_class") or self.connection_class

        class PairedSocket(base):
            def on_connect_check_health(self, check_health=True):
                try:
                    super().on_connect_check_health(check_health=check_health)
                    self.verify_destination()
                except BaseException:
                    # Even a non-Redis error must not leave an unchecked fd in the pool.
                    self.disconnect()
                    raise

            def verify_destination(self):
                if isinstance(self, UnixDomainSocketConnection):
                    self.send_command("INFO", "server", check_health=False)
                    if parse_info(self.read_response()).get("tcp_port") != 0:
                        raise RedisConnectionError("broker_not_socket_only")
                expected = os.environ.get("AQ_EXPECTED_PAIR")
                if not expected and os.environ.get("AQ_REQUIRE_REGISTERED_DB") != "1":
                    # Standalone offline fixtures do not opt into an application installation.
                    return
                if not expected:
                    # Standalone maintenance inside a container, not launched by the
                    # long-lived supervisor: read the actual admitted PG registration.
                    try:
                        with connect(os.environ) as db:
                            expected = admitted_pair(
                                db, os.environ, os.environ["POSTGRES_HOST"].startswith("/")
                            )
                    except (psycopg.Error, StartupError):
                        raise RedisConnectionError("broker_database_identity_unavailable") from None
                self.send_command("MGET", BROKER_MARKER, PAIR_KEY, check_health=False)
                legacy = (
                    expected == "legacy-web-fixture"
                    and os.environ.get("AQ_S08_FIXTURE_SCHEDULE") == "1"
                )
                if self.read_response() != [
                    os.environ["AQ_INSTANCE_ID"].encode(),
                    None if legacy else expected.encode(),
                ]:
                    # redis-py disconnects this socket on a RedisError from its connection hook.
                    raise RedisConnectionError(
                        "broker_pair_mismatch: refusing another Redis destination"
                    )

        params["connection_class"] = PairedSocket
        return params


class AdmittedTransport(transport.Transport):
    Channel = AdmittedChannel


class RedisTransportSelection:
    def get_transport_cls(self):
        cls = super().get_transport_cls()
        return AdmittedTransport if cls is transport.Transport else cls


class PairedPooledConnection(RedisTransportSelection, PooledConnection):
    pass


class PairedPool(ConnectionPool):
    def new(self):
        return PairedPooledConnection(self, **dict(self.connection._info(resolve=False)))


class BrokerConnection(RedisTransportSelection, Connection):
    def Pool(self, limit=None, **kwargs):
        # Stock Kombu constructs PooledConnection rather than this subclass;
        # ordinary task.apply_async() must receive the same guard as explicit producers.
        return PairedPool(self, limit, **kwargs)


class PairedAMQP(AMQP):
    Connection = BrokerConnection
