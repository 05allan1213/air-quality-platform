"""Shared foreground supervision; OS-specific ownership lives in the two adapters."""

import signal
from contextlib import contextmanager
from time import monotonic, sleep

from runtime_files import StartupError

from .beat_guard import BEAT_EXITS


class Supervisor:
    def __init__(self, root, backend, environment):
        self.root = root
        self.backend = backend
        self.environment = environment
        self.children = {}
        self.stopping = False

    @contextmanager
    def signals(self):
        def request_stop(*_):
            self.stopping = True

        signals = [signal.SIGINT, signal.SIGTERM]
        if hasattr(signal, "SIGBREAK"):
            signals.append(signal.SIGBREAK)
        previous = {sig: signal.signal(sig, request_stop) for sig in signals}
        try:
            yield
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)

    def status(self, name):
        return self.children[name][0].poll()

    def wait(self, name, seconds):
        deadline = monotonic() + seconds
        while monotonic() < deadline and not self.stopping:
            if (code := self.status(name)) is not None:
                if code != 0:
                    raise StartupError(f"{name}_exited_{code}")
                self.finished(name)
                return
            sleep(0.05)
        if self.stopping:
            raise InterruptedError
        raise StartupError(f"{name}_timeout")

    def ready(self, name, condition, seconds):
        deadline = monotonic() + seconds
        while monotonic() < deadline and not self.stopping:
            self.assert_running()
            if condition():
                self.assert_running()
                print(f"[air-quality] ready {name}", flush=True)
                return
            sleep(0.2)
        if self.stopping:
            raise InterruptedError
        raise StartupError(f"{name}_readiness_timeout")

    def assert_running(self):
        for name in self.children:
            if (code := self.status(name)) is not None:
                if name == "beat" and code in BEAT_EXITS:
                    raise StartupError(BEAT_EXITS[code])
                raise StartupError(f"{name}_exited_{code}")

    def serve(self):
        while not self.stopping:
            self.assert_running()
            sleep(0.2)
