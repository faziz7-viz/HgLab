"""Dedicated review worker and controlled recovery entry point."""
from contextlib import ExitStack
from langsmith import tracing_context
from psycopg import Error as DatabaseError

from .graph import build_graph
from .nodes import WorkflowNodes
from .service import ReviewError
from .journal import OutcomeUnknown
from app.retrieval.providers import RetrievalError


class Worker:
    def __init__(self, service, saver, *, hybrid, context, evidence, graph_service, tracer=None):
        self.service=service;self.saver=saver;self.hybrid=hybrid;self.context=context
        self.evidence=evidence;self.graph_service=graph_service;self.tracer=tracer

    def run_once(self, run_id, *, pause_after=None, on_barrier=None):
        if pause_after not in (None,'fuse') or (pause_after and on_barrier is None):
            raise ValueError('Invalid acceptance barrier')
        row=self.service.get(run_id)
        if row['status']!='queued': return False
        needs_recover=False
        with ExitStack() as stack:
            try:
                lease=stack.enter_context(self.service.owned(run_id))
            except ReviewError as error:
                if str(error) in ('WORKER_OWNERSHIP_LOST','RUN_NOT_RESUMABLE'): return False
                raise
            nodes=WorkflowNodes(lease,hybrid=self.hybrid,context=self.context,evidence=self.evidence,graph_service=self.graph_service)
            graph=build_graph(nodes.node,self.saver,profile_id=row['profile']['id'],route=nodes.route,interrupt_after=['fuse'] if pause_after else None)
            config={'configurable':{'thread_id':str(lease.run_id)}}
            state=None if self.saver.get_tuple(config) else {
                'schema_version':'m11-state-v1','run_id':str(lease.run_id),'workspace_id':str(self.service.settings.workspace_id),
                'input_ref':str(lease.run_id),'profile_id':row['profile']['id'],'configuration_hash':row['configuration_hash'],
                'corpus_snapshot_id':str(row['corpus_snapshot_id']),'registry_snapshot_id':str(row['registry_snapshot_id']),
                'registry_revision':row['registry_revision'],'repair_count':0,
            }
            try:
                with tracing_context(enabled=False):
                    graph.invoke(state,config,durability='sync')
                    if pause_after:
                        snapshot=graph.get_state(config)
                        checkpoint_id=snapshot.config['configurable']['checkpoint_id']
                        if 'rerank' not in snapshot.next or not snapshot.values.get('search_id'):
                            raise RuntimeError('Acceptance barrier checkpoint unavailable')
                        on_barrier({'event':'acceptance_barrier','run_id':str(lease.run_id),'stage':'fuse','checkpoint_id':checkpoint_id})
            except DatabaseError:
                # Release the advisory lock, then inspect durable journal state.
                # Received bytes can be safely replayed; submitted-only calls
                # recover as outcome-unknown and are never reissued.
                needs_recover=True
            except Exception as error:
                code=str(error) if isinstance(error,ReviewError) else getattr(error,'code',None) if isinstance(error,RetrievalError) else None
                if isinstance(error,OutcomeUnknown): code='PROVIDER_OUTCOME_UNKNOWN'
                allowed={'SNAPSHOT_REVOKED','SNAPSHOT_NOT_READY','FILTER_SCOPE_MISMATCH','REGISTRY_SOURCE_UNAVAILABLE',
                         'RUN_DEADLINE_EXCEEDED','PROVIDER_OUTCOME_UNKNOWN','PROVIDER_RESPONSE_INVALID','VERIFICATION_FAILED',
                         'WORKER_OWNERSHIP_LOST','CANCEL_REQUESTED','RUN_BUDGET_EXCEEDED','GRAPH_UNAVAILABLE'}
                if code=='WORKER_OWNERSHIP_LOST': raise ReviewError(code) from None
                self.service.finish(lease,'cancelled' if code=='CANCEL_REQUESTED' else 'failed',code if code in allowed else 'INTERNAL_ERROR')
        if needs_recover:
            self.service.recover(run_id)
        if self.tracer and self.service.get(run_id)['status'] in ('completed','insufficient','degraded','failed','cancelled'):
            try:self.tracer.deliver(run_id)
            except Exception:
                try:
                    with self.service.store.connect() as c:
                        c.execute("UPDATE review_runs SET trace_delivery_status='failed' WHERE workspace_id=%s AND id=%s",(self.service.settings.workspace_id,run_id))
                except Exception:pass
        return True


def parse_args(argv=None):
    import argparse
    from uuid import UUID
    parser=argparse.ArgumentParser(description='Durable evidence-review worker')
    parser.add_argument('--run-id')
    parser.add_argument('--once',action='store_true')
    parser.add_argument('--recover-only',action='store_true')
    parser.add_argument('--trace-only',action='store_true')
    parser.add_argument('--pause-after',choices=['fuse'])
    args=parser.parse_args(argv)
    if args.run_id:
        try:
            if str(UUID(args.run_id))!=args.run_id: raise ValueError()
        except ValueError:
            parser.error('run-id must be a canonical UUID')
    if args.pause_after and (not args.run_id or not args.once or args.recover_only or args.trace_only):
        parser.error('pause-after requires --run-id and --once')
    if args.recover_only and (not args.run_id or args.trace_only):
        parser.error('recover-only requires --run-id and excludes trace-only')
    if args.trace_only and (not args.run_id or args.once):
        parser.error('trace-only requires --run-id and excludes --once')
    return args


def main(argv=None):
    import json
    import time
    from datetime import datetime,timezone
    from app.config import Settings
    from app.context.service import ContextService
    from app.evidence.service import EvidenceService
    from app.graph.service import GraphService
    from app.registry.service import RegistryService
    from app.retrieval.hybrid_service import HybridService
    from .checkpoints import postgres_saver
    from .execution import ExecutionService
    from .trace import WorkflowTrace

    args=parse_args(argv)
    settings=Settings()
    hybrid=HybridService(settings)
    context=ContextService(settings,hybrid=hybrid)
    evidence=EvidenceService(settings,context=context)
    graph_service=GraphService(settings,registry=RegistryService(settings,evidence=evidence))
    service=ExecutionService(settings,hybrid=hybrid)
    tracer=None
    try:
        service.initialize()
        if args.recover_only:
            service.recover(args.run_id)
            return 0
        tracer=WorkflowTrace(service)
        if args.trace_only:
            if service.get(args.run_id)['status'] not in ('completed','insufficient','degraded','failed','cancelled'):
                raise ReviewError('RUN_NOT_RESUMABLE')
            tracer.deliver(args.run_id)
            return 0
        with postgres_saver(settings.database_url.get_secret_value()) as saver:
            worker=Worker(service,saver,hybrid=hybrid,context=context,evidence=evidence,graph_service=graph_service,tracer=tracer)
            if args.run_id:
                if args.pause_after:
                    def barrier(value):
                        print(json.dumps(value,separators=(',',':')),flush=True)
                        while True:
                            row=service.get(args.run_id)
                            if row['cancel_requested_at']: raise ReviewError('CANCEL_REQUESTED')
                            left=(row['deadline_at']-datetime.now(timezone.utc)).total_seconds()
                            if left<=0: raise ReviewError('RUN_DEADLINE_EXCEEDED')
                            time.sleep(min(.25,left))
                    worker.run_once(args.run_id,pause_after='fuse',on_barrier=barrier)
                else:
                    worker.run_once(args.run_id)
                return 0
            while True:
                with service.store.connect() as c:
                    recoverable=c.execute("SELECT id FROM review_runs WHERE workspace_id=%s AND status IN ('running','interrupted','queued') ORDER BY created_at LIMIT 100",(settings.workspace_id,)).fetchall()
                for row in recoverable:
                    service.recover(row['id'])
                with service.store.connect() as c:
                    job=c.execute("SELECT id FROM review_runs WHERE workspace_id=%s AND status='queued' ORDER BY created_at,id LIMIT 1",(settings.workspace_id,)).fetchone()
                if job:
                    worker.run_once(job['id'])
                if args.once:
                    return 0
                if not job:
                    time.sleep(.5)
    finally:
        graph_service.provider.close()
        if tracer is not None and hasattr(tracer,'close'):tracer.close()


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        # Never log provider bodies, request content, DSNs or secrets.
        raise SystemExit('Review worker failed; inspect local status for a safe code.') from None
