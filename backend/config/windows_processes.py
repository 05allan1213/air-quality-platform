"""Windows 10/11: assign a *suspended* child to a kill-on-close Job before it can fork."""

import msvcrt
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from uuid import uuid4

import win32api
import win32con
import win32event
import win32job
import win32process
from runtime_files import StartupError

from .host_processes import Supervisor


class Process:
    def __init__(self, process, pid, job, stop):
        self.process, self.pid, self.job, self.stop_event = process, pid, job, stop

    def poll(self):
        if win32event.WaitForSingleObject(self.process, 0) == win32event.WAIT_OBJECT_0:
            return win32process.GetExitCodeProcess(self.process)
        return None

    def close(self):
        self.job.Close()  # last handle: OS terminates this tree, not unrelated processes
        self.process.Close()
        self.stop_event.Close()


_lifetime_job = None


def supervise_tree():
    """All subsequent children inherit this kill-on-close Job at process creation."""
    global _lifetime_job
    if _lifetime_job is None:
        job = win32job.CreateJobObject(None, "")
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
        # This non-inheritable handle belongs to the OS for the supervisor's entire life,
        # including interpreter teardown. Closing it manually would terminate the supervisor.
        _lifetime_job = job.Detach()


class Children(Supervisor):
    @contextmanager
    def lock(self, roles):
        with ExitStack() as stack:
            for role in sorted(roles):
                file = stack.enter_context(open(self.root / f"launch-{role}.lock", "a+b"))
                file.seek(0)
                try:
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    raise StartupError(f"{role}_already_supervised") from None
            yield

    def start(self, name, args, *, role=None, extra_env=None, quiet=False):
        if self.stopping:
            raise InterruptedError
        supervise_tree()
        event_name = "Local\\aq-stop-" + uuid4().hex
        with ExitStack() as resources:
            stop = win32event.CreateEvent(None, True, False, event_name)
            resources.callback(stop.Close)
            job = win32job.CreateJobObject(None, "")
            resources.callback(job.Close)
            info = win32job.QueryInformationJobObject(
                job, win32job.JobObjectExtendedLimitInformation
            )
            info["BasicLimitInformation"]["LimitFlags"] |= (
                win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            )
            win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
            env = (
                self.environment
                | (extra_env or {})
                | {
                    "AQ_WIN_STOP": event_name,
                    "AQ_CHILD_QUIET": str(int(quiet)),
                    "AQ_CHILD_ROLE": name,
                }
            )
            cmd = subprocess.list2cmdline([sys.executable, "-m", "config.windows_child", *args])
            proc, thread, pid, _ = win32process.CreateProcess(
                sys.executable,
                cmd,
                None,
                None,
                False,
                win32con.CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
                env,
                str(self.backend),
                win32process.STARTUPINFO(),
            )
            try:
                win32job.AssignProcessToJobObject(job, proc)
                win32process.ResumeThread(thread)
            except BaseException:
                win32api.TerminateProcess(proc, 1)
                proc.Close()
                raise
            finally:
                thread.Close()
            self.children[name] = (Process(proc, pid, job, stop), role or name)
            resources.pop_all()
        print(f"[air-quality] started {name} pid={pid}", flush=True)
        return self.children[name][0]

    def finished(self, name):
        self.children.pop(name)[0].close()

    def stop(self):
        graceful = True
        for name in ("beat", "worker", "s03_reconcile_due", "web"):
            if name not in self.children:
                continue
            child, _ = self.children[name]
            win32event.SetEvent(child.stop_event)
            if win32event.WaitForSingleObject(child.process, 15_000) != win32event.WAIT_OBJECT_0:
                graceful = False
                win32job.TerminateJobObject(child.job, 1)
                win32event.WaitForSingleObject(child.process, 5000)
            code = child.poll()
            self.finished(name)
            print(f"[air-quality] stopped {name} exit={code}", flush=True)
        return graceful
