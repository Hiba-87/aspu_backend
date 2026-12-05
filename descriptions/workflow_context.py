from contextlib import contextmanager
from contextvars import ContextVar


_workflow_write_allowed = ContextVar(
    'spec_submission_workflow_write_allowed', default=False
)


def _submission_workflow_write_allowed():
    return _workflow_write_allowed.get()


@contextmanager
def _allow_submission_workflow_write():
    token = _workflow_write_allowed.set(True)
    try:
        yield
    finally:
        _workflow_write_allowed.reset(token)
