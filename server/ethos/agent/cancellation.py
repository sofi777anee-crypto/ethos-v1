"""Per-request cooperative cancellation with interruptible HTTP and local commands."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
import queue
import signal
import socket
import subprocess
import threading
import time
import urllib.request


class TurnCancelled(BaseException):
    """Control flow, never a tool error or a provider failure to retry."""


class TurnControl:
    def __init__(self, request_id):
        self.request_id = request_id
        self.event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks = set()

    def check(self):
        if self.event.is_set():
            raise TurnCancelled("Request cancelled")

    def cancel(self):
        with self._lock:
            self.event.set()
            callbacks = list(self._callbacks)
        for callback in callbacks:
            try:
                callback()
            except Exception:
                pass

    @contextmanager
    def interrupt_with(self, callback):
        with self._lock:
            self._callbacks.add(callback)
            cancelled = self.event.is_set()
        try:
            if cancelled:
                callback()
            self.check()
            yield
        finally:
            with self._lock:
                self._callbacks.discard(callback)


_current = ContextVar("turn_control", default=None)


@contextmanager
def cancellation_scope(control):
    marker = _current.set(control)
    try:
        control.check()
        yield
    finally:
        _current.reset(marker)


def check_cancelled():
    control = _current.get()
    if control:
        control.check()


def current_control():
    return _current.get()


@contextmanager
def cancellable_lock(lock, control):
    while not lock.acquire(timeout=0.05):
        control.check()
    try:
        control.check()
        yield
    finally:
        lock.release()


@contextmanager
def cancellable_urlopen(request, timeout=45):
    control = _current.get()
    if control is None:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            yield response
        return
    control.check()
    result = queue.Queue()
    handoff = threading.Lock()
    abandoned = threading.Event()

    def open_connection():
        try:
            response = urllib.request.urlopen(request, timeout=timeout)
        except BaseException as exc:
            result.put((None, exc))
            return
        with handoff:
            if abandoned.is_set():
                response.close()
            else:
                result.put((response, None))

    # Only connection establishment is delegated; parsing and agent state stay
    # on the owning request thread. A cancelled opener closes its eventual result.
    threading.Thread(target=open_connection, daemon=True).start()
    response = None
    try:
        while True:
            control.check()
            try:
                response, error = result.get(timeout=0.05)
                break
            except queue.Empty:
                continue
        if error:
            control.check()
            raise error

        def interrupt_read():
            sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        with control.interrupt_with(interrupt_read):
            try:
                yield response
            except Exception:
                control.check()
                raise
            control.check()
    finally:
        with handoff:
            abandoned.set()
            if response is None:
                try:
                    response, _ = result.get_nowait()
                except queue.Empty:
                    pass
        if response is not None:
            response.close()


def run_cancellable(args, **kwargs):
    control = _current.get()
    if control is None:
        timeout = kwargs.pop("timeout", None)
        check = kwargs.pop("check", False)
        if kwargs.pop("capture_output", False):
            kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        proc = subprocess.Popen(args, start_new_session=True, **kwargs)
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout, stderr = proc.communicate()
            raise subprocess.TimeoutExpired(args, timeout, output=stdout, stderr=stderr)
        result = subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result
    control.check()
    timeout = kwargs.pop("timeout", None)
    check = kwargs.pop("check", False)
    if kwargs.pop("capture_output", False):
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc = subprocess.Popen(args, start_new_session=True, **kwargs)

    def terminate_group():
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    started = time.monotonic()
    try:
        with control.interrupt_with(terminate_group):
            while True:
                control.check()
                try:
                    stdout, stderr = proc.communicate(timeout=0.1)
                    control.check()
                    result = subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)
                    if check:
                        result.check_returncode()
                    return result
                except subprocess.TimeoutExpired:
                    if timeout is not None and time.monotonic() - started >= timeout:
                        raise subprocess.TimeoutExpired(args, timeout)
    finally:
        if proc.poll() is None:
            terminate_group()
        proc.communicate()
