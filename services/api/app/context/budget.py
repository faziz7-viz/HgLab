import json
from datetime import datetime, timezone
from app.config import ROOT

def m00_cost(workspace):
    path = ROOT / '.local' / 'm00-generation-reservation.json'
    if not path.exists(): return 0.0
    try:
        report = json.loads(path.read_text())
        date = datetime.fromisoformat(report['started_at']).astimezone(timezone.utc).date()
        if str(report['workspace_id']) != str(workspace) or date != datetime.now(timezone.utc).date(): return 0.0
        value = report.get('estimated_actual_usd') if report.get('state') == 'settled' else report['reserved_usd']
        value = float(value)
        if not 0 <= value <= 5: raise ValueError()
        return value
    except (ValueError, TypeError, KeyError, OSError):
        return 5.0

def total(connection, workspace):
    dense = connection.execute("SELECT COALESCE(sum(COALESCE(actual_usd,reserved_usd)),0) AS total FROM dense_reservations WHERE workspace_id=%s AND created_at >= date_trunc('day',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'", (workspace,)).fetchone()['total']
    exists = connection.execute("SELECT to_regclass('context_reservations') AS relation").fetchone()['relation']
    context = connection.execute("SELECT COALESCE(sum(COALESCE(actual_usd,reserved_usd)),0) AS total FROM context_reservations WHERE workspace_id=%s AND created_at >= date_trunc('day',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'", (workspace,)).fetchone()['total'] if exists else 0
    exists = connection.execute("SELECT to_regclass('evidence_reservations') AS relation").fetchone()['relation']
    evidence = connection.execute("SELECT COALESCE(sum(COALESCE(actual_usd,reserved_usd)),0) AS total FROM evidence_reservations WHERE workspace_id=%s AND created_at >= date_trunc('day',now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'", (workspace,)).fetchone()['total'] if exists else 0
    exists = connection.execute("SELECT to_regclass('review_budget_envelopes') AS relation").fetchone()['relation']
    workflow = connection.execute("SELECT COALESCE(sum(remaining_usd),0) AS total FROM review_budget_envelopes WHERE workspace_id=%s AND admission_day=(now() AT TIME ZONE 'UTC')::date", (workspace,)).fetchone()['total'] if exists else 0
    exists = connection.execute("SELECT to_regclass('review_call_budgets') AS relation").fetchone()['relation']
    workflow_calls = connection.execute("SELECT COALESCE(sum(COALESCE(actual_usd,reserved_usd)),0) AS total FROM review_call_budgets WHERE workspace_id=%s AND admission_day=(now() AT TIME ZONE 'UTC')::date", (workspace,)).fetchone()['total'] if exists else 0
    return float(dense) + float(context) + float(evidence) + float(workflow) + float(workflow_calls) + m00_cost(workspace)


def active_review_slots(connection, workspace):
    """Count active workflow runs and unowned legacy drafts exactly once."""
    legacy = connection.execute("SELECT count(*) AS n FROM evidence_drafts WHERE workspace_id=%s AND status IN ('queued','running') AND workflow_run_id IS NULL", (workspace,)).fetchone()['n']
    exists = connection.execute("SELECT to_regclass('review_runs') AS relation").fetchone()['relation']
    workflows = connection.execute("SELECT count(*) AS n FROM review_runs WHERE workspace_id=%s AND status IN ('queued','running','interrupted')", (workspace,)).fetchone()['n'] if exists else 0
    return legacy + workflows
