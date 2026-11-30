"""One absolute wall-clock budget for admission, acquisition and durable publication."""
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
from threading import Timer
from time import monotonic
from types import SimpleNamespace
from uuid import UUID

from app.integrations.open_targets.client import MCPClient
from app.integrations.open_targets.service import run_diagnostic
from .service import context_id
from .store import admit_attempt, owner, publish, save_event

ALLOWANCE = 20
PAPER_RESERVE = 60
HANDOFF = 5


def launch(lease, phase, until, reason):
    """Process startup, waiting and replay all consume the same monotonic deadline."""
    if until<=monotonic():
        return 'TIMEOUT'
    settings=lease.service.settings
    argv=[sys.executable,'-m','app.external_context.runner',phase,str(settings.workspace_id),
          str(lease.run_id),str(lease.token),str(until),reason]
    env={**os.environ,'DATABASE_URL':settings.database_url.get_secret_value(),'ARTIFACT_DIR':str(settings.artifact_dir)}
    cache_hours=getattr(settings,'external_context_cache_hours',None)
    if cache_hours is not None:
        env['EXTERNAL_CONTEXT_CACHE_HOURS']=str(cache_hours)
    try:
        with subprocess.Popen(argv,cwd=Path(__file__).parents[2],env=env,stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as child:
            try:
                rc=child.wait(timeout=max(0,until-monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                return 'TIMEOUT'
    except OSError:
        return 'TRANSPORT_ERROR'
    return 'OK' if rc==0 else 'TIMEOUT' if rc==124 else 'ATTEMPT_INTERRUPTED'


def query(lease):
    started=monotonic()
    window=min(ALLOWANCE,(lease.deadline_at-datetime.now(timezone.utc)).total_seconds()-PAPER_RESERVE)
    # The fallback was already committed at run admission. No database lock,
    # pin check, child startup or receipt replay may borrow the paper reserve.
    if window>0:
        until=started+window
        reason='PAPER_TIME_RESERVED'
        if window>HANDOFF:
            reason=launch(lease,'acquire',until-HANDOFF,'OK')
        # If only handoff time remains, an earlier worker may still have
        # committed receipts. Use that time only for local replay.
        launch(lease,'publish',until,reason)
    return context_id(lease.run_id)


def main():
    from app.config import Settings
    from app.graph.deadline import bounded_local_seconds
    from app.workflows.execution import ExecutionService
    phase=sys.argv[1]
    workspace,rid,token=map(UUID,sys.argv[2:5])
    until=float(sys.argv[5]);reason=sys.argv[6];remaining=until-monotonic()
    if phase not in ('acquire','publish') or reason not in ('OK','TIMEOUT','TRANSPORT_ERROR','ATTEMPT_INTERRUPTED','PAPER_TIME_RESERVED') or not 0<remaining<=ALLOWANCE:
        return 124
    # If the parent exits, even a stalled DB statement or HTTP call cannot
    # outlive the deadline. PostgreSQL rolls back an uncommitted publication.
    watchdog=Timer(remaining,lambda:os._exit(124));watchdog.daemon=True;watchdog.start()
    try:
        with bounded_local_seconds(remaining):
            service=ExecutionService(Settings(workspace_id=workspace))
            lease=SimpleNamespace(service=service,run_id=rid,token=token)
            if phase=='publish':
                # An unadmitted call cannot have receipts. Let the immutable
                # admission fallback represent an interrupted preflight.
                with service.store.connect() as c:
                    owner(c,workspace,rid,token)
                    attempt=c.execute('SELECT id FROM external_attempts WHERE workspace_id=%s AND run_id=%s',(workspace,rid)).fetchone()
                if attempt:
                    publish(lease,str(attempt['id']),None if reason=='OK' else reason)
                return 0
            identity,fresh=admit_attempt(lease)
            if not fresh:
                return 1
            row=service.get(rid)
            service.validate_pins(row)
            if service.settings.external_context_cache_hours and publish(lease,identity,None,try_cache=True):
                return 0
            save_event(service.store,rid,token,'started',{})
            with MCPClient(observer=lambda kind,value:save_event(service.store,rid,token,kind,value)) as client:
                run_diagnostic(client,**row['input']['external_scope'])
            return 0
    finally:
        watchdog.cancel()


if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception:
        sys.exit(1)
