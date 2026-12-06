"""Admit the actual Django connection before it can expose a cursor to migrations or business code."""

import os

from django.db.backends.postgresql.base import DatabaseWrapper as PostgreSQL

from ..instance_identity import admitted_pair, broker_ready


class DatabaseWrapper(PostgreSQL):
    def get_new_connection(self, conn_params):
        db = super().get_new_connection(conn_params)
        if os.environ.get("AQ_EXPECTED_PAIR") or os.environ.get("AQ_REQUIRE_REGISTERED_DB") == "1":
            try:
                # No application cursor has been returned. Commit only read-only verification;
                # Django will configure ordinary transaction semantics after this hook returns.
                with db.transaction():
                    db.execute("SET LOCAL search_path TO pg_catalog, public")
                    admitted_pair(db, os.environ, os.environ["POSTGRES_HOST"].startswith("/"))
                    if not os.environ.get("AQ_EXPECTED_PAIR"):
                        # One-off management command in an application container, outside
                        # its supervisor: require both original registrations on this connection.
                        broker_ready(os.environ, db=db)
            except BaseException:
                db.close()
                raise
        return db
