"""Internal orchestration of canonical stage adapters, not an HTTP entrypoint."""
from app.retrieval.service import digest
from app.graph.deadline import bounded_local_seconds, check
from .context_stages import ContextStages
from .evidence_stages import EvidenceStages
from .graph_stages import GraphStages
from .retrieval_stages import RetrievalStages
from .service import ReviewError


class WorkflowNodes:
    def __init__(self, lease, *, hybrid, context, evidence, graph_service):
        self.lease=lease;self.hybrid=hybrid;self.context=context;self.evidence=evidence;self.graph=graph_service
        self.retrieval=RetrievalStages(hybrid);self.context_stages=ContextStages(context)
        self.evidence_stages=EvidenceStages(evidence);self.graph_stages=GraphStages(graph_service)

    def node(self,name):
        def execute(state):
            revision=2 if name in ('repair','recheck') else 1
            self.lease.service.begin_stage(self.lease,name,revision)
            result=getattr(self,'_'+name)(state)
            check()
            if name=='check_overlap' and self.lease.service.load_stage_ref(self.lease,'check_overlap',1,result['overlap_ref'])['output']['coverage']=='not_assessable':
                self.lease.service.skip_stages(self.lease,['check_overlap'],'GRAPH_NOT_ASSESSABLE')
            elif name=='rerank' and self.lease.service.load_stage_ref(self.lease,'rerank',1,result['rerank_response_ref'])['output']['mode']=='empty':
                self.lease.service.skip_stages(self.lease,['rerank'],self._empty_reason(state))
            elif name!='finalize':
                self.lease.service.end_stage(self.lease,name,revision)
            return result
        def run(state):
            if name=='query_open_targets':
                return self._query_open_targets(state)
            if name in {'validate_scope','normalize_query','prepare_retrieval','fuse','select_context','bind_draft','reconcile_evidence','finalize'}:
                with bounded_local_seconds(5):
                    with bounded_local_seconds(min(5,self.lease.guard())):
                        return execute(state)
            return execute(state)
        return run

    def _validate_scope(self,state):
        self.lease.guard();return {}

    def _query_open_targets(self,state):
        from app.external_context.runner import query
        return {'external_context_ref':query(self.lease)}

    def _normalize_query(self,state):
        self.lease.guard();return {}

    def _prepare_retrieval(self,state):
        return {'prepared_search_id':self.retrieval.prepare(self.lease)['output_ref']}

    def _retrieve_dense(self,state):
        return {'dense_result_ref':self.retrieval.dense(self.lease,state['prepared_search_id'])['output_ref']}

    def _retrieve_lexical(self,state):
        return {'lexical_result_ref':self.retrieval.lexical(self.lease,state['prepared_search_id'])['output_ref']}

    def _fuse(self,state):
        result=self.retrieval.fuse(self.lease,state['prepared_search_id'],state['dense_result_ref'],state['lexical_result_ref'])
        return {'search_id':result['output']['search_id']}

    def _rerank(self,state):
        return {'rerank_response_ref':self.context_stages.rerank(self.lease,state['search_id'])['output_ref']}

    def _select_context(self,state):
        result=self.context_stages.select(self.lease,state['search_id'],state['rerank_response_ref'])
        return {'context_id':result['output']['context_id']}

    def _bind_draft(self,state):
        draft=self.evidence.create_owned(state['context_id'],self.lease)
        with self.evidence.store.connect() as c:
            pin=c.execute('SELECT assessment_id FROM registry_draft_pins WHERE workspace_id=%s AND draft_id=%s',(self.evidence.settings.workspace_id,draft['id'])).fetchone()
        if not pin: raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE')
        return {'draft_id':draft['id'],'assessment_id':str(pin['assessment_id']),'revision':1,'repair_count':0}

    def _extract_evidence(self,state):
        return {'extraction_ref':self.evidence_stages.extract(self.lease,state['draft_id'])['output_ref']}

    def _check_overlap(self,state):
        result=self.graph_stages.check(self.lease,state['draft_id'])
        return {'overlap_ref':result['output_ref'],'graph_result_ids':result['output']['results']}

    def _reconcile_evidence(self,state):
        overlap=self.lease.service.load_stage_ref(self.lease,'check_overlap',1,state['overlap_ref'])['output']
        run=self.lease.service.get(self.lease.run_id)
        if overlap['assessment_id']!=state['assessment_id'] or overlap['evidence_registry_snapshot_id']!=str(run['registry_snapshot_id']):
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        for identity in overlap['results']:
            result=self.graph.result(identity)
            if (result['assessment_id']!=state['assessment_id'] or result['evidence_registry_snapshot_id']!=str(run['registry_snapshot_id'])
                    or result['registry_revision']!=run['registry_revision']):
                raise ReviewError('FILTER_SCOPE_MISMATCH')
        key=digest({'assessment_id':state['assessment_id'],'overlap_ref':state['overlap_ref'],'extraction_ref':state['extraction_ref']})
        marker=self.lease.service.complete_stage(self.lease,'reconcile_evidence',1,key,{'assessment_id':state['assessment_id'],'overlap_ref':state['overlap_ref']})
        return {'reconciliation_ref':marker['output_ref']}

    def _draft_answer(self,state):
        return {'draft_proposal_ref':self.evidence_stages.draft(self.lease,state['draft_id'],state['extraction_ref'])['output_ref']}

    def _verify_citations(self,state):
        return {'verification_ref':self.evidence_stages.support(self.lease,state['draft_id'],state['draft_proposal_ref'])['output_ref']}

    def _repair(self,state):
        result=self.evidence_stages.repair(self.lease,state['draft_id'],state['verification_ref'])
        return {'draft_proposal_ref':result['output_ref'],'revision':2,'repair_count':1}

    def _recheck(self,state):
        return {'verification_ref':self.evidence_stages.recheck(self.lease,state['draft_id'],state['draft_proposal_ref'])['output_ref']}

    def _finalize(self,state):
        if 'draft_id' not in state:
            self.lease.service.finish(self.lease,'insufficient');return {}
        if 'overlap_ref' not in state:
            self.evidence_stages.finalize_empty(self.lease,state['draft_id'],state['extraction_ref']);return {}
        context=self.context.get(state['context_id'])
        repair_limited=any(event['code']=='REPAIR_BUDGET_UNAVAILABLE' for event in self.lease.service.events(self.lease.run_id))
        self.evidence_stages.finalize(self.lease,state['draft_id'],state['verification_ref'],state['overlap_ref'],
                                      revision=state['revision'],operational_degraded=context['mode']=='fused_fallback',repair_limited=repair_limited)
        return {}

    def _empty_reason(self,state):
        run=self.lease.service.get(self.lease.run_id)
        if not run['scope']['eligible_chunk_ids']:return 'EMPTY_SCOPE'
        if not self.hybrid.get_search(state['search_id'])['results']:return 'NO_RETRIEVAL_RESULTS'
        return 'NO_SELECTED_CONTEXT'

    def route(self,stage,state):
        with bounded_local_seconds(5):
            with bounded_local_seconds(min(5,self.lease.guard())):
                return self._route(stage,state)

    def _route(self,stage,state):
        self.lease.guard()
        if stage=='select_context':
            if self.context.get(state['context_id'])['context_chunk_ids']:return 'bind_draft'
            self.lease.service.skip_stages(self.lease,['bind_draft','extract_evidence','check_overlap','reconcile_evidence','draft_answer','verify_citations','repair','recheck'],self._empty_reason(state))
            return 'finalize'
        if stage=='extract_evidence':
            result=self.lease.service.load_stage_ref(self.lease,'extract_evidence',1,state['extraction_ref'])['output']
            if result['records']:return 'check_overlap'
            self.lease.service.skip_stages(self.lease,['check_overlap','reconcile_evidence','draft_answer','verify_citations','repair','recheck'],'NO_ACCEPTED_EVIDENCE')
            return 'finalize'
        if stage=='verify_citations':
            verification=self.lease.service.load_stage_ref(self.lease,'verify_citations',1,state['verification_ref'])['output']
            proposal=self.lease.service.load_stage_ref(self.lease,'draft_answer',1,state['draft_proposal_ref'])['output']
            needs=bool(proposal['errors'] or any(c['verification_status']=='unresolved' for c in verification['claims']))
            if not needs:
                self.lease.service.skip_stages(self.lease,['repair','recheck'],'REPAIR_NOT_NEEDED')
                return 'finalize'
            with self.lease.service.store.connect() as c:
                budget=c.execute('SELECT remaining_usd FROM review_budget_envelopes WHERE workspace_id=%s AND run_id=%s',(self.lease.service.settings.workspace_id,self.lease.run_id)).fetchone()
            if budget and float(budget['remaining_usd'])>=.078 and self.lease.guard()>40:return 'repair'
            self.lease.service.skip_stages(self.lease,['repair','recheck'],'REPAIR_BUDGET_UNAVAILABLE')
            return 'finalize'
        raise ReviewError('INTERNAL_ERROR')
