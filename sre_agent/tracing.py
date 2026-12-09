"""One correlation ID per investigation; emit metadata only."""
from contextlib import contextmanager
import json
import sys
from time import monotonic
from uuid import uuid4


def local_sink(event):
    print(json.dumps(event), file=sys.stderr)


class LangSmithSink:
    """Replace this placeholder with an opt-in LangSmith exporter."""
    def __init__(self):
        raise NotImplementedError("LangSmith tracing placeholder: exporter is not configured")


class RunTrace:
    def __init__(self, sink=None):
        self.run_id = str(uuid4())
        self.sink = sink

    @contextmanager
    def span(self, name):
        started = monotonic()
        fields = {}
        try:
            yield fields
        except Exception as exc:
            fields["error_type"] = type(exc).__name__
            raise
        finally:
            if self.sink:
                self.sink(dict(run_id=self.run_id, operation=name,
                               elapsed_ms=round((monotonic()-started)*1000, 3), **fields))
