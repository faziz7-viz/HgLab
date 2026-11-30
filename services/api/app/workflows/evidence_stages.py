"""Replayable adapters over M08's canonical evidence extraction helpers.

Internal only: the worker must orchestrate outcomes and never expose unverified
stage payloads as a completed draft.
"""
from hashlib import sha256
import json
from copy import deepcopy
from uuid import UUID, uuid4
from datetime import datetime, timezone

from psycopg.types.json import Jsonb
from app.evidence.contracts import DraftResult
from app.retrieval.service import now

from app.evidence.pipeline import extract_records_diagnostic
from app.evidence.proposals import Extraction, Draft, Support
from app.retrieval.service import digest
from .service import ReviewError


class EvidenceStages:
    def __init__(self, evidence, *, generator=None):
        self.evidence = evidence
        self.generator = generator or evidence.generator

    def extract(self, lease, draft_id):
        lease.guard()
        with self.evidence.store.connect() as c:
            row = c.execute('SELECT workflow_run_id FROM evidence_drafts WHERE workspace_id=%s AND id=%s',
                            (self.evidence.settings.workspace_id,draft_id)).fetchone()
        if not row or row['workflow_run_id'] != lease.run_id:
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        draft = self.evidence.get(draft_id)
        context = self.evidence.context.get(draft['context_id'])
        mappings = self.evidence.store.selected_mappings(context)
        run = lease.service.get(lease.run_id)
        prompt = {'question':run['input']['normalized_question'],
                  'mappings':[{'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],
                               'source_start':m['source_start'],'source_end':m['source_end'],
                               'text':m['span_text'][m['source_start']:m['source_end']]} for m in mappings]}
        prompt_json = json.dumps(prompt,ensure_ascii=False,separators=(',',':'))
        if len(prompt_json.encode()) > 30000:
            raise ReviewError('PROVIDER_RESPONSE_INVALID')
        request = self.generator.prepare_request('extract',prompt_json,Extraction.model_json_schema())
        request_hash = sha256(request).hexdigest()
        input_hash = digest({'draft_id':str(draft_id),'context_id':context['id'],
                             'request_hash':request_hash,'configuration_hash':draft['configuration_hash']})
        completed = lease.service.load_stage(lease,'extract_evidence',1,input_hash)
        if completed is not None:
            return completed
        raw = lease.service.invoke_raw_once(lease,'extract',1,request_hash,
                                            lambda timeout: self.generator.submit(request,timeout_s=timeout))
        try:
            proposal, usage = self.generator.parse_response(raw)
            if any(type(usage.get(k)) is not int or usage[k]<0 for k in ('input_tokens','output_tokens')) or usage['input_tokens']>40000 or usage['output_tokens']>2000:
                raise ValueError()
            cost = (usage['input_tokens']*.75+usage['output_tokens']*4.5)/1000000
            lease.service.settle_call(lease,'extract',1,cost,input_tokens=usage['input_tokens'],output_tokens=usage['output_tokens'])
            checked = Extraction.model_validate(proposal).model_dump(mode='json')
            records, outcomes = extract_records_diagnostic(checked['items'],mappings)
        except (ValueError, TypeError, KeyError):
            raise ReviewError('PROVIDER_RESPONSE_INVALID') from None
        return lease.service.complete_stage(lease,'extract_evidence',1,input_hash,{'records':records,'outcomes':outcomes})

    def draft(self, lease, draft_id, extraction_ref):
        lease.guard()
        with self.evidence.store.connect() as c:
            row = c.execute('SELECT workflow_run_id FROM evidence_drafts WHERE workspace_id=%s AND id=%s',
                            (self.evidence.settings.workspace_id,draft_id)).fetchone()
        if not row or row['workflow_run_id'] != lease.run_id:
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        draft = self.evidence.get(draft_id)
        saved = lease.service.load_stage_ref(lease,'extract_evidence',1,extraction_ref)
        records = saved['output']['records']
        if not records:
            raise ReviewError('INVALID_REQUEST')
        question = lease.service.get(lease.run_id)['input']['normalized_question']
        prompt = {'question':question,'evidence':[{**record['evidence'],'quote':record['quote']} for record in records]}
        prompt_json = json.dumps(prompt,ensure_ascii=False,separators=(',',':'))
        if len(prompt_json.encode()) > 30000:
            raise ReviewError('PROVIDER_RESPONSE_INVALID')
        request = self.generator.prepare_request('draft',prompt_json,Draft.model_json_schema())
        request_hash = sha256(request).hexdigest()
        input_hash = digest({'draft_id':str(draft_id),'extraction_ref':str(extraction_ref),
                             'request_hash':request_hash,'configuration_hash':draft['configuration_hash']})
        completed = lease.service.load_stage(lease,'draft_answer',1,input_hash)
        if completed is not None:
            return completed
        raw = lease.service.invoke_raw_once(lease,'draft',1,request_hash,
                                            lambda timeout: self.generator.submit(request,timeout_s=timeout))
        try:
            proposal, usage = self.generator.parse_response(raw)
            if any(type(usage.get(k)) is not int or usage[k]<0 for k in ('input_tokens','output_tokens')) or usage['input_tokens']>40000 or usage['output_tokens']>2000:
                raise ValueError()
            cost = (usage['input_tokens']*.75+usage['output_tokens']*4.5)/1000000
            lease.service.settle_call(lease,'draft',1,cost,input_tokens=usage['input_tokens'],output_tokens=usage['output_tokens'])
            checked = Draft.model_validate(proposal).model_dump(mode='json')
            claims,citations,errors,index_ids = self.evidence._claims(checked,records,1)
        except (ValueError, TypeError, KeyError):
            raise ReviewError('PROVIDER_RESPONSE_INVALID') from None
        output = {'proposal':checked,'claims':claims,'citations':citations,'errors':errors,
                  'index_ids':{str(key):value for key,value in index_ids.items()},'extraction_ref':str(extraction_ref)}
        return lease.service.complete_stage(lease,'draft_answer',1,input_hash,output)

    def support(self, lease, draft_id, proposal_ref):
        return self._support(lease,draft_id,proposal_ref,revision=1)

    def recheck(self, lease, draft_id, proposal_ref):
        return self._support(lease,draft_id,proposal_ref,revision=2)

    def _support(self, lease, draft_id, proposal_ref, *, revision):
        lease.guard()
        with self.evidence.store.connect() as c:
            owner = c.execute('SELECT workflow_run_id FROM evidence_drafts WHERE workspace_id=%s AND id=%s',
                              (self.evidence.settings.workspace_id,draft_id)).fetchone()
        if not owner or owner['workflow_run_id'] != lease.run_id:
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        draft = self.evidence.get(draft_id)
        proposal = lease.service.load_stage_ref(lease,'draft_answer' if revision == 1 else 'repair',revision,proposal_ref)['output']
        records = lease.service.load_stage_ref(lease,'extract_evidence',1,proposal['extraction_ref'])['output']['records']
        mappings = self.evidence.store.selected_mappings(self.evidence.context.get(draft['context_id']))
        claims, citations = deepcopy(proposal['claims']), deepcopy(proposal['citations'])
        payload = self.evidence._support_request(mappings,claims,citations,records)
        prompt = json.dumps(payload,ensure_ascii=False,separators=(',',':'))
        if len(prompt.encode()) > 30000:
            raise ReviewError('PROVIDER_RESPONSE_INVALID')
        # The no-claim path avoids any paid support call.
        operation = 'support' if revision == 1 else 'recheck'
        stage = 'verify_citations' if revision == 1 else 'recheck'
        request = self.generator.prepare_request(operation,prompt,Support.model_json_schema()) if payload['claims'] else b''
        request_hash = sha256(request).hexdigest()
        input_hash = digest({'draft_id':str(draft_id),'proposal_ref':str(proposal_ref),
                             'request_hash':request_hash,'configuration_hash':draft['configuration_hash']})
        completed = lease.service.load_stage(lease,stage,revision,input_hash)
        if completed is not None:
            return completed
        if payload['claims']:
            raw = lease.service.invoke_raw_once(lease,operation,revision,request_hash,
                                                lambda timeout: self.generator.submit(request,timeout_s=timeout))
            try:
                response, usage = self.generator.parse_response(raw)
                if any(type(usage.get(k)) is not int or usage[k]<0 for k in ('input_tokens','output_tokens')) or usage['input_tokens']>40000 or usage['output_tokens']>2000:
                    raise ValueError()
                cost = (usage['input_tokens']*.75+usage['output_tokens']*4.5)/1000000
                lease.service.settle_call(lease,operation,revision,cost,input_tokens=usage['input_tokens'],output_tokens=usage['output_tokens'])
                checked = Support.model_validate(response).model_dump(mode='json')
                self.evidence._apply_support(claims,citations,records,payload,checked)
            except (ValueError,TypeError,KeyError):
                raise ReviewError('VERIFICATION_FAILED') from None
        return lease.service.complete_stage(lease,stage,revision,input_hash,
                                             {'claims':claims,'citations':citations,'proposal_ref':str(proposal_ref)})

    def repair(self, lease, draft_id, verification_ref):
        lease.guard()
        with self.evidence.store.connect() as c:
            owner = c.execute('SELECT workflow_run_id FROM evidence_drafts WHERE workspace_id=%s AND id=%s',
                              (self.evidence.settings.workspace_id,draft_id)).fetchone()
        if not owner or owner['workflow_run_id'] != lease.run_id:
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        draft = self.evidence.get(draft_id)
        verification = lease.service.load_stage_ref(lease,'verify_citations',1,verification_ref)['output']
        proposal = lease.service.load_stage_ref(lease,'draft_answer',1,verification['proposal_ref'])['output']
        records = lease.service.load_stage_ref(lease,'extract_evidence',1,proposal['extraction_ref'])['output']['records']
        errors = list(proposal['errors'])
        errors.extend(sorted({check for claim in verification['claims'] if claim['verification_status']=='unresolved' for check in claim['checks']}))
        if not errors:
            raise ReviewError('INVALID_REQUEST')
        question = lease.service.get(lease.run_id)['input']['normalized_question']
        prompt = {'question':question,'evidence':[{**record['evidence'],'quote':record['quote']} for record in records],'errors':errors}
        prompt_json = json.dumps(prompt,ensure_ascii=False,separators=(',',':'))
        if len(prompt_json.encode())>30000:
            raise ReviewError('PROVIDER_RESPONSE_INVALID')
        request = self.generator.prepare_request('repair',prompt_json,Draft.model_json_schema())
        request_hash = sha256(request).hexdigest()
        input_hash = digest({'draft_id':str(draft_id),'verification_ref':str(verification_ref),
                             'request_hash':request_hash,'configuration_hash':draft['configuration_hash']})
        completed = lease.service.load_stage(lease,'repair',2,input_hash)
        if completed is not None:
            return completed
        raw = lease.service.invoke_raw_once(lease,'repair',2,request_hash,
                                            lambda timeout: self.generator.submit(request,timeout_s=timeout))
        try:
            response, usage = self.generator.parse_response(raw)
            if any(type(usage.get(k)) is not int or usage[k]<0 for k in ('input_tokens','output_tokens')) or usage['input_tokens']>40000 or usage['output_tokens']>2000:
                raise ValueError()
            cost=(usage['input_tokens']*.75+usage['output_tokens']*4.5)/1000000
            lease.service.settle_call(lease,'repair',2,cost,input_tokens=usage['input_tokens'],output_tokens=usage['output_tokens'])
            checked=Draft.model_validate(response).model_dump(mode='json')
            claims,citations,errors,index_ids=self.evidence._claims(checked,records,2)
        except (ValueError,TypeError,KeyError):
            raise ReviewError('PROVIDER_RESPONSE_INVALID') from None
        output={'proposal':checked,'claims':claims,'citations':citations,'errors':errors,
                'index_ids':{str(key):value for key,value in index_ids.items()},'extraction_ref':proposal['extraction_ref']}
        return lease.service.complete_stage(lease,'repair',2,input_hash,output)

    def _publication_sources(self, lease, mappings):
        from app.registry.service import RegistryService
        registry=RegistryService(self.evidence.settings,evidence=self.evidence)
        run=lease.service.get(lease.run_id)
        detail=registry.snapshot_detail(run['registry_snapshot_id'])
        if detail['snapshot']['id']!=str(run['registry_snapshot_id']) or detail['snapshot']['revision']!=run['registry_revision'] or digest(detail['snapshot'])!=run['registry_hash']:
            raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE')
        documents={UUID(m['document_id']) for m in mappings}
        documents.update(UUID(a['document_id']) for a in detail['assertions'])
        return registry,sorted(documents)

    def finalize(self, lease, draft_id, verification_ref, overlap_ref, *, revision, operational_degraded=False, repair_limited=False):
        """Atomically validate/publish a verified owned draft and terminal run."""
        if type(revision) is not int or revision not in (1,2):
            raise ReviewError('INVALID_REQUEST')
        lease.guard()
        draft=self.evidence.get(draft_id)
        verification=lease.service.load_stage_ref(lease,'verify_citations' if revision==1 else 'recheck',revision,verification_ref)['output']
        proposal=lease.service.load_stage_ref(lease,'draft_answer' if revision==1 else 'repair',revision,verification['proposal_ref'])['output']
        extraction=lease.service.load_stage_ref(lease,'extract_evidence',1,proposal['extraction_ref'])['output']
        overlap=lease.service.load_stage_ref(lease,'check_overlap',1,overlap_ref)['output']
        if overlap.get('status') not in {'not_assessed','ready','stale','unavailable','truncated'} or overlap.get('coverage') not in {'not_assessable','available','bounded_subset','unavailable'}:
            raise ReviewError('CONFIGURATION_MISMATCH')
        records=extraction['records']; claims=verification['claims'];citations=verification['citations']
        model=proposal['proposal'];index_ids={int(k):v for k,v in proposal['index_ids'].items()}
        result=deepcopy(draft)
        result.update(revision=revision,evidence=[r['evidence'] for r in records],claims=claims,citations=citations,
                      limitations=model['limitations'][:18 if repair_limited else 19],unanswered_questions=model['unanswered_questions'],conflicts=[])
        if len(model['limitations'])>(18 if repair_limited else 19): result['warnings'].append('Some proposed limitations were omitted to preserve the output limit.')
        if repair_limited: result['limitations'].append('A bounded repair was not attempted because remaining time or budget was insufficient.')
        for conflict in model['conflicts']:
            if any(type(i) is not int or i not in index_ids for i in conflict['claim_indexes']):
                warning='A proposed conflict was rejected because a referenced claim was unavailable.'
                if warning not in result['warnings']: result['warnings'].append(warning)
                continue
            result['conflicts'].append({'claim_ids':[index_ids[i] for i in conflict['claim_indexes']],'summary':conflict['summary']})
        if proposal['errors']: result['warnings'].append('Some proposed claims were rejected.')
        if any(outcome['code']!='accepted' for outcome in extraction['outcomes']): result['warnings'].append('Some proposed evidence was rejected.')
        result['limitations'].append('Machine support checks are not expert review. All claims require exact wording in every cited quotation; quantitative claims also require a safe source.')
        supported=sum(claim['verification_status']=='supported' for claim in claims)
        answer='supported' if claims and supported==len(claims) and not result['unanswered_questions'] and not result['conflicts'] else 'partial' if supported else 'insufficient'
        status='insufficient' if not supported else 'degraded' if operational_degraded or overlap['status'] in {'stale','unavailable','truncated'} else 'completed'
        mappings=self.evidence.store.selected_mappings(self.evidence.context.get(result['context_id']))
        registry,document_ids=self._publication_sources(lease,mappings)
        lease.guard()
        lease.assert_ownership()
        with lease.connection.transaction():
            c=lease.connection
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.evidence.settings.workspace_id}:dense:budget',))
            # Match removal's document -> run lock order; withdrawal cannot
            # interleave with publication after these source locks are held.
            if document_ids:
                locked_docs=c.execute('SELECT id,state FROM documents WHERE workspace_id=%s AND id=ANY(%s) FOR SHARE',(self.evidence.settings.workspace_id,document_ids)).fetchall()
                if len(locked_docs)!=len(document_ids) or any(x['state']=='removed' for x in locked_docs): raise ReviewError('SNAPSHOT_REVOKED')
            run=c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.evidence.settings.workspace_id,lease.run_id)).fetchone()
            if not run or run['owner_token']!=lease.token or run['status']!='running': raise ReviewError('WORKER_OWNERSHIP_LOST')
            if run['cancel_requested_at']: raise ReviewError('CANCEL_REQUESTED')
            if run['source_revoked_at']: raise ReviewError('SNAPSHOT_REVOKED')
            if run['deadline_at']<=datetime.now(timezone.utc): raise ReviewError('RUN_DEADLINE_EXCEEDED')
            if lease.service._unknown(c,lease.run_id): raise ReviewError('PROVIDER_OUTCOME_UNKNOWN')
            locked=c.execute('SELECT workflow_run_id,status FROM evidence_drafts WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.evidence.settings.workspace_id,draft_id)).fetchone()
            if not locked or locked['workflow_run_id']!=lease.run_id or locked['status'] not in ('queued','running'): raise ReviewError('FILTER_SCOPE_MISMATCH')
            current=self.evidence.context.get(result['context_id'])
            if self.evidence.store.selected_mappings(current)!=mappings: raise ReviewError('FILTER_SCOPE_MISMATCH')
            calls=c.execute("SELECT count(*) AS n,COALESCE(sum(input_tokens),0) AS inp,COALESCE(sum(output_tokens),0) AS out,COALESCE(sum(actual_usd),0) AS cost,COALESCE(bool_or(actual_usd IS NULL),false) AS uncertain FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s AND operation=ANY(%s)",
                            (self.evidence.settings.workspace_id,lease.run_id,['extract','draft','support','repair','recheck'])).fetchone()
            result['usage'].update(generation_calls=calls['n'],input_tokens=calls['inp'],output_tokens=calls['out'],estimated_generation_usd=float(calls['cost']),uncertain=calls['uncertain'])
            result.update(status='completed',answer_status=answer,finished_at=now())
            DraftResult.model_validate(result)
            if revision==2:
                prior=c.execute("SELECT payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage='verify_citations' AND revision=1",(self.evidence.settings.workspace_id,lease.run_id)).fetchone()
                if not prior: raise ReviewError('VERIFICATION_FAILED')
                c.execute('INSERT INTO evidence_draft_revisions(id,workspace_id,draft_id,revision,payload) VALUES(%s,%s,%s,1,%s)',
                          (uuid4(),self.evidence.settings.workspace_id,draft_id,Jsonb({'claims':prior['payload']['claims'],'citations':prior['payload']['citations']})))
            c.execute('INSERT INTO evidence_draft_revisions(id,workspace_id,draft_id,revision,payload) VALUES(%s,%s,%s,%s,%s)',
                      (uuid4(),self.evidence.settings.workspace_id,draft_id,revision,Jsonb({'claims':claims,'citations':citations,'evidence':result['evidence']})))
            self.evidence._validate_completed(result,mappings,connection=c)
            c.execute('UPDATE evidence_drafts SET status=%s,result=%s,audit=%s WHERE workspace_id=%s AND id=%s',
                      ('completed',Jsonb(result),Jsonb(self.evidence._audit(result)),self.evidence.settings.workspace_id,draft_id))
            pin=c.execute('SELECT assessment_id FROM registry_draft_pins WHERE workspace_id=%s AND draft_id=%s',(self.evidence.settings.workspace_id,draft_id)).fetchone()
            if not pin: raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE')
            assessment=registry._get_assessment(c,pin['assessment_id'])
            if assessment['basis']!='original_draft' or assessment['draft_id']!=str(draft_id) or assessment['evidence_registry_snapshot_id']!=str(run['registry_snapshot_id']) or assessment['registry_revision']!=run['registry_revision']:
                raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE')
            c.execute('UPDATE review_runs SET draft_id=%s,assessment_id=%s,answer_status=%s WHERE workspace_id=%s AND id=%s',
                      (draft_id,pin['assessment_id'],answer,self.evidence.settings.workspace_id,lease.run_id))
            lease.service._terminal(c,lease.run_id,status)
        return result

    def finalize_empty(self, lease, draft_id, extraction_ref):
        """Publish canonical insufficient M08 evidence after an empty extraction."""
        lease.guard()
        draft=self.evidence.get(draft_id)
        extraction=lease.service.load_stage_ref(lease,'extract_evidence',1,extraction_ref)['output']
        if extraction['records']:
            raise ReviewError('CONFIGURATION_MISMATCH')
        mappings=self.evidence.store.selected_mappings(self.evidence.context.get(draft['context_id']))
        registry,document_ids=self._publication_sources(lease,mappings)
        result=deepcopy(draft)
        result['warnings'].append('No usable evidence was extracted from the selected context.')
        result['limitations'].append('Machine support checks are not expert review. All claims require exact wording in every cited quotation; quantitative claims also require a safe source.')
        result.update(status='completed',answer_status='insufficient',finished_at=now())
        lease.guard();lease.assert_ownership()
        with lease.connection.transaction():
            c=lease.connection
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.evidence.settings.workspace_id}:dense:budget',))
            # Match removal's document -> run lock order; withdrawal cannot
            # interleave with publication after these source locks are held.
            if document_ids:
                locked_docs=c.execute('SELECT id,state FROM documents WHERE workspace_id=%s AND id=ANY(%s) FOR SHARE',(self.evidence.settings.workspace_id,document_ids)).fetchall()
                if len(locked_docs)!=len(document_ids) or any(x['state']=='removed' for x in locked_docs): raise ReviewError('SNAPSHOT_REVOKED')
            run=c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.evidence.settings.workspace_id,lease.run_id)).fetchone()
            if not run or run['owner_token']!=lease.token or run['status']!='running': raise ReviewError('WORKER_OWNERSHIP_LOST')
            if run['cancel_requested_at']: raise ReviewError('CANCEL_REQUESTED')
            if run['source_revoked_at']: raise ReviewError('SNAPSHOT_REVOKED')
            if run['deadline_at']<=datetime.now(timezone.utc): raise ReviewError('RUN_DEADLINE_EXCEEDED')
            if lease.service._unknown(c,lease.run_id): raise ReviewError('PROVIDER_OUTCOME_UNKNOWN')
            row=c.execute('SELECT workflow_run_id,status FROM evidence_drafts WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.evidence.settings.workspace_id,draft_id)).fetchone()
            if not row or row['workflow_run_id']!=lease.run_id or row['status'] not in ('queued','running'): raise ReviewError('FILTER_SCOPE_MISMATCH')
            current=self.evidence.context.get(result['context_id'])
            if self.evidence.store.selected_mappings(current)!=mappings: raise ReviewError('FILTER_SCOPE_MISMATCH')
            calls=c.execute("SELECT count(*) AS n,COALESCE(sum(input_tokens),0) AS inp,COALESCE(sum(output_tokens),0) AS out,COALESCE(sum(actual_usd),0) AS cost,COALESCE(bool_or(actual_usd IS NULL),false) AS uncertain FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s AND operation=ANY(%s)",
                            (self.evidence.settings.workspace_id,lease.run_id,['extract','draft','support','repair','recheck'])).fetchone()
            result['usage'].update(generation_calls=calls['n'],input_tokens=calls['inp'],output_tokens=calls['out'],estimated_generation_usd=float(calls['cost']),uncertain=calls['uncertain'])
            DraftResult.model_validate(result)
            c.execute('INSERT INTO evidence_draft_revisions(id,workspace_id,draft_id,revision,payload) VALUES(%s,%s,%s,1,%s)',
                      (uuid4(),self.evidence.settings.workspace_id,draft_id,Jsonb({'claims':[],'citations':[],'evidence':[]})))
            self.evidence._validate_completed(result,mappings,connection=c)
            c.execute("UPDATE evidence_drafts SET status='completed',result=%s,audit=%s WHERE workspace_id=%s AND id=%s",(Jsonb(result),Jsonb(self.evidence._audit(result)),self.evidence.settings.workspace_id,draft_id))
            pin=c.execute('SELECT assessment_id FROM registry_draft_pins WHERE workspace_id=%s AND draft_id=%s',(self.evidence.settings.workspace_id,draft_id)).fetchone()
            if not pin: raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE')
            assessment=registry._get_assessment(c,pin['assessment_id'])
            if assessment['basis']!='original_draft' or assessment['draft_id']!=str(draft_id) or assessment['evidence_registry_snapshot_id']!=str(run['registry_snapshot_id']) or assessment['registry_revision']!=run['registry_revision']:
                raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE')
            c.execute("UPDATE review_runs SET draft_id=%s,assessment_id=%s,answer_status='insufficient' WHERE workspace_id=%s AND id=%s",(draft_id,pin['assessment_id'],self.evidence.settings.workspace_id,lease.run_id))
            lease.service._terminal(c,lease.run_id,'insufficient')
        return result
