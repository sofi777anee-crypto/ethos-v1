"""Request-local stream observations; providers may be shared between tenants."""

from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter


_observer = ContextVar("llm_stream_observer", default=None)


@contextmanager
def observe_llm(callback):
    token = _observer.set(callback)
    try:
        yield
    finally:
        _observer.reset(token)


def observe_stream(event_type, **payload):
    callback = _observer.get()
    if callback is not None:
        callback(event_type, payload)


class StreamTiming:
    def __init__(self, request_bytes):
        self.started = perf_counter()
        self.request_bytes = request_bytes
        self.marks = {}
        self.argument_chars = 0
        self.text_chars = 0
        self.calls = {}
        self.completed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.finish(self.completed and exc_type is None)

    def mark(self, name):
        self.marks.setdefault(name, round((perf_counter() - self.started) * 1000, 2))

    def tool(self, call_id, name):
        if call_id in self.calls and (not name or self.calls[call_id] == name):
            return
        self.calls[call_id] = name
        self.mark("first_tool_ms")
        if name:
            self.mark("first_tool_name_ms")
        observe_stream("tool_preparing", call_id=call_id, name=name)

    def finish(self, completed):
        elapsed = round((perf_counter() - self.started) * 1000, 2)
        first = self.marks.get("first_output_ms")
        observe_stream("llm_stream_timing", **self.marks, elapsed_ms=elapsed,
                       generation_ms=round(elapsed - first, 2) if first is not None else None,
                       request_bytes=self.request_bytes, argument_chars=self.argument_chars,
                       text_chars=self.text_chars, completed=completed)
