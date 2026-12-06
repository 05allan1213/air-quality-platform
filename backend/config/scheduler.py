"""One admitted Beat, fenced at both the ORM and actual queue write."""

from django_celery_beat.schedulers import DatabaseScheduler
from kombu.messaging import Producer

from .beat_guard import BeatGuardError, BeatLease, BeatLeaseLost
from .pulses import record


class GuardedProducer(Producer):
    def __init__(self, connection, scheduler):
        super().__init__(connection, auto_declare=False)
        self.scheduler = scheduler
        scheduler.lease.activate(self.channel)
        # Pinned Kombu Redis direct exchange resolves its real route then calls Channel._put.
        self.channel._put = self.enqueue

    def enqueue(self, queue, message, **kwargs):
        beat = self.scheduler
        pending = beat.pending_entry
        if not pending or pending[0] != message["headers"].get("periodic_task_name"):
            raise BeatLeaseLost("beat_schedule_entry_mismatch")
        beat.lease.verify()
        beat.lease.enqueue(self.channel, queue, message, pending[1:])
        beat._dirty.add(pending[0])  # ack or proven duplicate; a lost reply is not an ack
        beat.pending_entry = None

    def publish(self, *args, headers=None, **kwargs):
        kwargs["retry"] = False
        return super().publish(
            *args,
            headers={**(headers or {}), "aq_beat_publisher": self.scheduler.lease.publisher},
            **kwargs,
        )


class ObservedScheduler(DatabaseScheduler):
    def __init__(self, *args, lazy=False, **kwargs):
        self.lease = None if lazy else BeatLease()
        self.pending_entry = None
        try:
            super().__init__(*args, lazy=lazy, **(kwargs | {"sync_every_tasks": 1}))
        except BaseException:
            if self.lease is not None:
                self.lease.close()
            if (connection := self.__dict__.pop("connection", None)) is not None:
                connection.release()
            raise

    def setup_schedule(self):
        connection = self.connection
        try:
            if connection.alt or connection.transport.driver_type != "redis":
                raise BeatGuardError("beat_broker_type")
            connection.ensure_connection(max_retries=0)
            self.producer = GuardedProducer(connection, self)
        except (OSError, *connection.connection_errors):
            raise BeatGuardError("beat_broker_unavailable") from None
        super().setup_schedule()

    def update_from_dict(self, mapping):
        # Do not let DatabaseScheduler.schedule_changed close the ORM connection
        # inside an open transaction. Gate model writes, then refresh outside it.
        entries = {}
        with self.lease.schedule_write():
            for name, fields in mapping.items():
                entry = self.Entry.from_entry(name, app=self.app, **fields)
                if entry.model.enabled:
                    entries[name] = entry
        self.schedule.update(entries)

    def all_as_schedule(self):
        with self.lease.schedule_write():
            return super().all_as_schedule()

    def is_due(self, entry):
        # ModelEntry.is_due may persist a disabled/expired/one-off row.
        with self.lease.schedule_write():
            return super().is_due(entry)

    def reserve(self, entry):
        if entry.name in self._dirty:
            self.sync()
            if entry.name in self._dirty:
                raise BeatLeaseLost("beat_schedule_sync_failed")
        count = entry.total_run_count
        self.pending_entry = (
            entry.name,
            entry.model.pk,
            f"{count}:{entry.last_run_at.isoformat() if count else 'first'}",
        )
        return next(entry)

    def tick(self, *args, **kwargs):
        self.lease.verify()
        delay = super().tick(*args, **kwargs)
        record("beat", self.lease.publisher)
        return delay

    def sync(self):
        if self.lease is not None and self.lease.active and self._dirty:
            with self.lease.schedule_write():
                # Upstream sync closes old connections and swallows DB errors. A failed
                # fenced write must leave this slot replayable, never acknowledged.
                names = tuple(self._dirty)
                for name in names:
                    self._schedule[name].save()
            self._dirty.difference_update(names)

    def close(self):
        if self.lease is not None:
            try:
                super().close()
            finally:
                self._finalize.cancel()
                self.lease.close()
                self.lease = None
