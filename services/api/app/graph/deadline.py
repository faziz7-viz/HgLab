"""Per-operation deadline shared by nested registry source validation."""
from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps
from time import monotonic
import psycopg

_deadline = ContextVar('graph_deadline', default=None)
_source_cache = ContextVar('graph_source_phase', default=None)
_local_cap = ContextVar('workflow_local_cap', default=False)


@contextmanager
def bounded_seconds(seconds):
    """Bound nested M10 operations by an existing caller's shorter deadline."""
    if type(seconds) not in (int,float) or not 0 < seconds <= 30:
        raise ValueError('Invalid graph deadline')
    existing=_deadline.get()
    token=_deadline.set(min(existing,monotonic()+seconds) if existing else monotonic()+seconds)
    try:
        yield
        check()
    finally:
        _deadline.reset(token)

@contextmanager
def bounded_local_seconds(seconds):
    # M10's reserve hints assume its own 30s operation; within a shorter
    # workflow local operation, enforce the actual remaining time instead.
    token=_local_cap.set(True)
    try:
        with bounded_seconds(seconds):
            yield
    finally:
        _local_cap.reset(token)

@contextmanager
def source_phase():
    token=_source_cache.set({})
    try: yield
    finally: _source_cache.reset(token)

def source_cache(): return _source_cache.get()

def check(reserve=0):
    deadline=_deadline.get()
    if _local_cap.get(): reserve=0
    if deadline is not None and monotonic()+reserve>=deadline: raise TimeoutError('Graph operation deadline')

def check_connect():
    deadline=_deadline.get()
    reserve=2 if _local_cap.get() else 3
    if deadline is not None and monotonic()+reserve>=deadline: raise TimeoutError('Graph operation deadline')

def bounded(fn):
    @wraps(fn)
    def wrapper(*args,**kwargs):
        existing=_deadline.get()
        token=_deadline.set(min(existing,monotonic()+30) if existing else monotonic()+30)
        try:
            result=fn(*args,**kwargs)
            check()
            return result
        finally: _deadline.reset(token)
    return wrapper

class DeadlineConnection(psycopg.Connection):
    """Cap each nested SQL statement by the remaining graph-operation budget."""
    def commit(self):
        check(3)
        result=super().commit()
        check()
        return result

    def execute(self, query, params=None, **kwargs):
        deadline=_deadline.get()
        if deadline is not None:
            remaining=deadline-monotonic()
            if remaining<=0: raise TimeoutError('Graph operation deadline')
            milliseconds=max(1,min(2000,int(remaining*1000)))
            super().execute("SELECT set_config('statement_timeout', %s, false)",(str(milliseconds),))
        return super().execute(query,params,**kwargs)
