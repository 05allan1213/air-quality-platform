"""Windows child receives a scoped stop event even without a console."""

import _thread
import os
import runpy
import signal
import sys
from threading import Thread

import win32con
import win32event


def main():
    event = win32event.OpenEvent(win32con.SYNCHRONIZE, False, os.environ.pop("AQ_WIN_STOP"))

    role = os.environ.pop("AQ_CHILD_ROLE")

    def interrupt():
        win32event.WaitForSingleObject(event, win32event.INFINITE)
        if role == "worker":
            from celery.worker import state

            state.should_stop = (
                0  # warm shutdown at the next consumer boundary, not SIGINT during business work
            )
        else:
            _thread.interrupt_main()

    # A supervisor owns all shutdown; no Windows console or shell is required.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    Thread(target=interrupt, daemon=True).start()
    if os.environ.pop("AQ_CHILD_QUIET") == "1":
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if role == "worker":
        from observations.windows_stage import start

        start()
    _, *args = sys.argv
    if args[0] == "-m":
        sys.argv = args[1:]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
    else:
        sys.argv = args
        runpy.run_path(args[0], run_name="__main__")


if __name__ == "__main__":
    main()
