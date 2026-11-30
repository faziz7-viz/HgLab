"""Pass approved local configuration in memory to the archived acceptance runtime."""
import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from m16_acceptance import PARENT_REPORT, continuation_paths, exclusive_file, inspect_report, load_continuation

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'services/api'))

def main():
    p=argparse.ArgumentParser()
    p.add_argument('checkout',type=Path)
    p.add_argument('--execute',action='store_true')
    p.add_argument('--continue-failed-acquisition',action='store_true')
    a=p.parse_args()
    tree=a.checkout.resolve()
    target=ROOT/'.local'/PARENT_REPORT
    binding=None
    if a.continue_failed_acquisition:
        marker, report, log = continuation_paths(target)
        if any(os.path.lexists(path) for path in (marker, report, log)):
            return inspect_report(report, fallback='continuation_claimed')
        assert a.execute, 'Explicit continuation execution required'
        binding, _ = load_continuation(target, tree)
    else:
        report=target
        log=target.with_suffix('.log')
        if target.exists():
            return inspect_report(target)
    assert (tree/'services/api/.venv/bin/python').is_file()
    assert not (tree/'.env').exists() and tree.is_relative_to(ROOT/'.local/m16-clean')
    assert a.execute
    from app.config import Settings
    from app.context.budget import total
    import psycopg
    from psycopg.rows import dict_row
    s=Settings()
    with psycopg.connect(s.database_url.get_secret_value(),row_factory=dict_row,connect_timeout=3,
            options='-c default_transaction_read_only=on -c statement_timeout=3000') as c:
        prior=sum(total(c,row['id']) for row in c.execute('SELECT id FROM ingestion_workspaces').fetchall())
    assert 0<=prior<=3.5
    workspace=binding['workspace_id'] if binding else str(uuid4())
    artifact_root=binding['artifact_root'] if binding else str(tree/'.local/acceptance-artifacts')
    env={k:os.environ[k] for k in ('PATH','HOME','TMPDIR','LANG') if k in os.environ}
    for k,v in s.model_dump().items():
        if v is None:continue
        if hasattr(v,'get_secret_value'):v=v.get_secret_value()
        env[k.upper()]=str(v).lower() if isinstance(v,bool) else str(v)
    env.update(WORKSPACE_ID=workspace,ARTIFACT_DIR=artifact_root,LANGSMITH_ENABLED='false',NEXT_TELEMETRY_DISABLED='1')
    # This launch record has no environment values or credentials.
    if not binding:
        launch=ROOT/'.local/m16-clean-launch.json'
        with os.fdopen(exclusive_file(launch),'w') as f:
            json.dump({'workspace_id':workspace,'checkout':str(tree),'prior_project_usd':prior,'max_new_known_reservations_usd':1.5},f)
    try:
        fd=exclusive_file(log)
    except FileExistsError:
        if binding:
            return inspect_report(report, fallback='continuation_claimed')
        raise
    command=['/usr/bin/caffeinate','-i',str(tree/'services/api/.venv/bin/python'),str(ROOT/'scripts/m16_acceptance.py'),
             '--checkout',str(tree),'--report',str(target),'--workspace-id',workspace,'--prior-project-spend-usd',str(prior),'--execute']
    if binding:
        command.append('--continue-failed-acquisition')
    with os.fdopen(fd,'wb') as f, ExitStack() as stack:
        pass_fds=()
        if binding:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            read_fd, write_fd = os.pipe()
            handoff = stack.enter_context(os.fdopen(read_fd, 'rb'))
            with os.fdopen(write_fd, 'w') as sender:
                json.dump(dict(binding, prior_project_spend_usd=prior), sender, allow_nan=False)
            command.extend(('--continuation-handoff-fd', str(handoff.fileno())))
            pass_fds=(handoff.fileno(),)
        result=subprocess.run(command,cwd=tree,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,
                              pass_fds=pass_fds,timeout=900,check=False)
    print(json.dumps({'exit':result.returncode,'workspace_id':workspace,'prior_project_usd':prior,'report':str(report.relative_to(ROOT))}))
    return result.returncode

if __name__=='__main__':
    if not __debug__:
        raise SystemExit('OPTIMIZED_EXECUTION_DISABLED: run acceptance with Python assertions enabled')
    try:raise SystemExit(main())
    except Exception as error:
        print('LAUNCH_STOPPED_NO_AUTOMATIC_RETRY '+type(error).__name__,file=sys.stderr);raise SystemExit(1) from None
