"""Local, bounded and restart-safe evidence draft operations."""
import json
import time
from uuid import UUID, uuid4
from psycopg.types.json import Jsonb
from app.context.budget import active_review_slots, total
from app.context.service import ContextService
from app.retrieval.providers import RetrievalError, normalize_input, input_hash
from app.retrieval.service import digest, now
from app.chunking.splitter import count_tokens
from .contracts import DraftResult
from .pipeline import extract_records_diagnostic
from .provider import Generator, MODEL, INSTRUCTIONS
from .proposals import Extraction, Draft, Support
from .store import EvidenceStore
from .verifier import CHECKER_VERSION, LEGACY_CHECKER_VERSION, SUPPORTED_CHECKER_VERSIONS
from .policy import GENERATED_NOTICE

CONFIG = {'model':MODEL,'version':'m08-evidence-v2','max_output_tokens':2000,'max_calls':5,'input_per_million':0.75,'output_per_million':4.5, 'price_checked_at':'2026-11-01', 'checker_version':CHECKER_VERSION, 'prompt_hash':digest(INSTRUCTIONS), 'schema_hash':digest({'extract':Extraction.model_json_schema(),'draft':Draft.model_json_schema(),'support':Support.model_json_schema()})}
CONFIG_HASH = digest(CONFIG)
# Five calls, each bounded to 40k input bytes and 2k output tokens.
RESERVE = .195

class EvidenceService:
    def __init__(self,settings,*,context=None,generator=None,tracer=None):
        self.settings=settings
        self.context=context or ContextService(settings,tracer=tracer)
        self.generator=generator or Generator(settings)
        self.store=EvidenceStore(settings)
        self.tracer=tracer

    def get(self,identity):
        with self.store.connect() as c:
            row=c.execute('SELECT * FROM evidence_drafts WHERE id=%s AND workspace_id=%s',(identity,self.settings.workspace_id)).fetchone()
            pin=c.execute('SELECT * FROM registry_draft_pins WHERE draft_id=%s AND workspace_id=%s',(identity,self.settings.workspace_id)).fetchone() if row else None
        if not row: raise RetrievalError('NOT_FOUND')
        context=self.context.get(row['context_id'])
        try:
            result=DraftResult.model_validate(row['result']).model_dump(mode='json')
            hash_input={'context_id':context['id'],'query_hash':context['query_hash'],'configuration_hash':result['configuration_hash']}
            if row['registry_required']:
                if not pin: raise ValueError('missing registry pin')
                with self.store.connect() as c:
                    saved=c.execute('SELECT payload FROM registry_assessments WHERE id=%s AND workspace_id=%s',(pin['assessment_id'],self.settings.workspace_id)).fetchone()
                    snapshot=c.execute('SELECT payload FROM registry_snapshots WHERE id=%s AND workspace_id=%s',(pin['snapshot_id'],self.settings.workspace_id)).fetchone()
                if not saved or not snapshot: raise ValueError('missing registry basis')
                assessment=saved['payload']
                if not pin['assessment_hash'] or digest(assessment) != pin['assessment_hash'] or assessment['basis'] != 'original_draft' or assessment['draft_id'] != str(identity) or assessment['context_id'] != context['id'] or assessment['snapshot_id'] != context['snapshot_id'] or assessment['evidence_registry_snapshot_id'] != str(pin['snapshot_id']): raise ValueError('invalid registry pin')
                hash_input['registry_snapshot_id']=str(pin['snapshot_id'])
            elif pin: raise ValueError('unexpected registry pin')
            if row['workflow_run_id'] is not None:
                hash_input['workflow_run_id']=str(row['workflow_run_id'])
            if result['id'] != str(row['id']) or result['context_id'] != context['id'] or result['search_id'] != context['search_id'] or result['snapshot_id'] != context['snapshot_id'] or result['query_hash'] != context['query_hash'] or row['request_hash'] != digest(hash_input) or result['status'] != row['status']:
                raise ValueError()
            mappings=self.store.selected_mappings(context)
            if result['status']=='completed': self._validate_completed(row['result'],mappings)
            return result
        except (ValueError,KeyError,TypeError):
            raise RetrievalError('FILTER_SCOPE_MISMATCH') from None

    def _validate_completed(self,result,mappings, *, connection=None):
        from contextlib import nullcontext
        from .verifier import locate, verify_claim
        with (nullcontext(connection) if connection is not None else self.store.connect()) as c:
            revision=c.execute('SELECT payload FROM evidence_draft_revisions WHERE workspace_id=%s AND draft_id=%s AND revision=%s',(self.settings.workspace_id,result['id'],result['revision'])).fetchone()
        if not revision or revision['payload']!={k:result[k] for k in ('claims','citations','evidence')}: raise ValueError('revision mismatch')
        evidence={e['id']:e for e in result['evidence']}; cites={c['id']:c for c in result['citations']}
        if len(evidence)!=len(result['evidence']) or len(cites)!=len(result['citations']): raise ValueError('duplicate identity')
        if len({c['checker_version'] for c in result['citations']})>1: raise ValueError('checker version mismatch')
        used=set()
        for claim in result['claims']:
            if len(claim['evidence_ids'])!=len(claim['citation_ids']) or not claim['citation_ids']: raise ValueError('missing citation')
            versions={cites[i]['checker_version'] for i in claim['citation_ids'] if i in cites}
            if len(versions)!=1: raise ValueError('checker version mismatch')
            checker_version=next(iter(versions))
            if checker_version not in SUPPORTED_CHECKER_VERSIONS: raise ValueError('checker version mismatch')
            checked=[]
            for evidence_id,cite_id in zip(claim['evidence_ids'],claim['citation_ids']):
                if evidence_id not in evidence or cite_id not in cites or cite_id in used: raise ValueError('foreign identity')
                used.add(cite_id);cite=cites[cite_id]
                if cite['claim_id']!=claim['id'] or cite['claim_revision']!=claim['revision']: raise ValueError('claim mismatch')
                matches=[m for m in mappings if locate(m,cite['chunk_id'],cite['source_span_id'],cite['source_start'],cite['source_end'],cite['quote'])]
                if len(matches)!=1: raise ValueError('invalid locator')
                m=matches[0]
                if any(cite[k]!=m[k] for k in ('document_id','version_id','metadata_revision_id','title','doi','canonical_url','coverage')): raise ValueError('invalid identity')
                if cite['chunk_id'] not in evidence[evidence_id]['chunk_ids'] or cite['source_span_id'] not in evidence[evidence_id]['source_span_ids']: raise ValueError('invalid evidence')
                checked.append(({'quote':cite['quote'],'quantitative_extraction_eligible':m['quantitative_extraction_eligible']},cite['support_check']))
            overall='supported' if all(v=='supported' for _,v in checked) else 'unsupported' if any(v=='unsupported' for _,v in checked) else 'unknown'
            verification=verify_claim(claim['claim_text'],[x for x,_ in checked],overall,checker_version=checker_version)
            if any(verify_claim(claim['claim_text'],[x],v,checker_version=checker_version)['status']!='supported' for x,v in checked): verification['status']='unresolved'
            if verification['status']!=claim['verification_status']: raise ValueError('verification mismatch')
            if claim['verification_status']=='supported':
                if checker_version==LEGACY_CHECKER_VERSION:
                    if 'source_wording_passed' not in claim['checks'] or 'source_wording_failed' in claim['checks']: raise ValueError('missing wording verification')
                elif not set(['identity_passed','location_passed']+verification['checks']) <= set(claim['checks']) or any(code.endswith('_failed') or code in ('count_basis_missing','support_unknown','support_unsupported','source_wording_passed') for code in claim['checks']):
                    raise ValueError('missing generated support verification')
        if used!=set(cites): raise ValueError('unbound citation')
        supported=sum(claim['verification_status']=='supported' for claim in result['claims'])
        expected='supported' if result['claims'] and supported==len(result['claims']) and not result['unanswered_questions'] and not result['conflicts'] else 'partial' if supported else 'insufficient'
        if result['answer_status']!=expected: raise ValueError('answer status mismatch')

    def create(self,context_id,question,key):
        key=self.context._key(key)
        try: context_id=UUID(str(context_id))
        except (TypeError,ValueError): raise RetrievalError('INVALID_REQUEST') from None
        if not isinstance(question,str) or not 1<=len(question)<=2000: raise RetrievalError('INVALID_REQUEST')
        question=normalize_input(question)
        if not question or count_tokens(question)>1000: raise RetrievalError('INVALID_REQUEST')
        with self.store.serialized('evidence'):
            context=self.context.get(context_id)
            if input_hash(question)!=context['query_hash']: raise RetrievalError('INVALID_REQUEST')
            mappings=self.store.selected_mappings(context)
            from app.registry.service import RegistryService
            registry=RegistryService(self.settings,evidence=self)
            with self.store.connect() as c:
                prior=c.execute("SELECT object_id FROM dense_idempotency WHERE workspace_id=%s AND operation='evidence' AND key=%s",(self.settings.workspace_id,key)).fetchone()
                if prior:
                    result=self.get(prior['object_id'])
                    if result['context_id'] != context['id'] or result['query_hash'] != context['query_hash'] or result['configuration_hash'] != CONFIG_HASH: raise RetrievalError('IDEMPOTENCY_CONFLICT')
                    result['cached']=True; return result
                c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:dense:budget',))
                dataset=registry.store.research_dataset(c)
                registry_snapshot=registry.store.snapshot(c,dataset['id'])
                request_hash=digest({'context_id':context['id'],'query_hash':context['query_hash'],'configuration_hash':CONFIG_HASH,'registry_snapshot_id':registry_snapshot['id']})
                row=c.execute('SELECT id FROM evidence_drafts WHERE workspace_id=%s AND request_hash=%s',(self.settings.workspace_id,request_hash)).fetchone()
                if row:
                    self.store.bind_key(c,'evidence',key,request_hash,row['id'])
                    identity=row['id']
                else:
                    if not self.generator.configured: raise RetrievalError('DRAFT_UNAVAILABLE')
                    active=active_review_slots(c,self.settings.workspace_id)
                    if active>=2: raise RetrievalError('DRAFT_LIMIT_REACHED')
                    context_cost=c.execute('SELECT COALESCE(sum(COALESCE(actual_usd,reserved_usd)),0) AS total FROM context_reservations WHERE workspace_id=%s AND context_id=%s',(self.settings.workspace_id,context_id)).fetchone()['total']
                    search_cost=c.execute('SELECT COALESCE(sum(COALESCE(actual_usd,reserved_usd)),0) AS total FROM dense_reservations WHERE workspace_id=%s AND hybrid_search_id=%s',(self.settings.workspace_id,context['search_id'])).fetchone()['total']
                    if float(context_cost)+float(search_cost)+RESERVE>.25 or total(c,self.settings.workspace_id)+RESERVE>5: raise RetrievalError('DRAFT_BUDGET_EXCEEDED')
                    identity=uuid4(); stamp=now()
                    result={'id':str(identity),'context_id':context['id'],'search_id':context['search_id'],'snapshot_id':context['snapshot_id'],
                            'query_hash':context['query_hash'],'configuration_hash':CONFIG_HASH,'created_at':stamp,'finished_at':None,
                            'status':'queued','answer_status':'draft','model':MODEL,'revision':1,'cached':False,'warnings':[], 'limitations':[],
                            'unanswered_questions':[],'conflicts':[],'evidence':[],'claims':[],'citations':[],
                            'usage':{'generation_calls':0,'input_tokens':0,'output_tokens':0,'estimated_generation_usd':0.,'reserved_generation_usd':RESERVE,'uncertain':False,'cost_status':'partial'},
                            'stages':[{'stage':'validate_scope','started_at':stamp,'ended_at':now(),'status':'succeeded'}], 'trace_id':str(uuid4()),'trace_delivery_status':'disabled'}
                    DraftResult.model_validate(result)
                    c.execute("INSERT INTO evidence_drafts(id,workspace_id,context_id,request_hash,status,result,registry_required) VALUES(%s,%s,%s,%s,'queued',%s,true)",(identity,self.settings.workspace_id,context_id,request_hash,Jsonb(result)))
                    assessment=registry._build_assessment(c,dataset['id'],identity,context['id'],[m['document_id'] for m in mappings],registry_snapshot,'original_draft',context['snapshot_id'])
                    c.execute('INSERT INTO registry_draft_pins(draft_id,workspace_id,snapshot_id,assessment_id,assessment_hash) VALUES(%s,%s,%s,%s,%s)',(identity,self.settings.workspace_id,registry_snapshot['id'],assessment['id'],digest(assessment)))
                    c.execute('UPDATE evidence_drafts SET audit=%s WHERE id=%s', (Jsonb(self._audit(result)),identity))
                    c.execute("INSERT INTO evidence_reservations(id,workspace_id,draft_id,reserved_usd,state) VALUES(%s,%s,%s,%s,'reserved')",(uuid4(),self.settings.workspace_id,identity,RESERVE))
                    self.store.bind_key(c,'evidence',key,request_hash,identity)
                    return result
            result=self.get(identity);result['cached']=True;return result

    def create_owned(self, context_id, lease):
        """Bind a workflow draft to its server-owned run and admission registry pin."""
        from app.registry.service import RegistryService
        from app.retrieval.hybrid_contracts import Parameters
        lease.guard()
        run = lease.service.get(lease.run_id)
        context = self.context.get(context_id)
        search = self.context.hybrid.get_search(context['search_id'])
        if (str(self.settings.workspace_id) != str(lease.service.settings.workspace_id)
                or context['snapshot_id'] != str(run['corpus_snapshot_id'])
                or context['query_hash'] != run['input']['query_hash']
                or search['filters'] != run['input']['filters']
                or search['parameters'] != Parameters().model_dump()):
            raise RetrievalError('FILTER_SCOPE_MISMATCH')
        mappings = self.store.selected_mappings(context)
        registry = RegistryService(self.settings,evidence=self)
        lease.guard()
        with self.store.connect() as c:
            owner = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                              (self.settings.workspace_id,lease.run_id)).fetchone()
            if not owner or owner['owner_token'] != lease.token or owner['status'] != 'running' or owner['cancel_requested_at'] or owner['source_revoked_at']:
                raise RetrievalError('DRAFT_UNAVAILABLE')
            existing = c.execute('SELECT id FROM evidence_drafts WHERE workspace_id=%s AND workflow_run_id=%s',
                                 (self.settings.workspace_id,lease.run_id)).fetchone()
            if existing:
                identity = existing['id']
            else:
                snapshot = c.execute('SELECT payload,dataset_id FROM registry_snapshots WHERE workspace_id=%s AND id=%s',
                                     (self.settings.workspace_id,run['registry_snapshot_id'])).fetchone()
                if not snapshot or digest(snapshot['payload']) != run['registry_hash']:
                    raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
                identity = uuid4(); stamp = now()
                result={'id':str(identity),'context_id':context['id'],'search_id':context['search_id'],'snapshot_id':context['snapshot_id'],
                        'query_hash':context['query_hash'],'configuration_hash':CONFIG_HASH,'created_at':stamp,'finished_at':None,
                        'status':'queued','answer_status':'draft','model':MODEL,'revision':1,'cached':False,'warnings':[], 'limitations':[],
                        'unanswered_questions':[],'conflicts':[],'evidence':[],'claims':[],'citations':[],
                        'usage':{'generation_calls':0,'input_tokens':0,'output_tokens':0,'estimated_generation_usd':0.,'reserved_generation_usd':RESERVE,'uncertain':False,'cost_status':'partial'},
                        'stages':[{'stage':'validate_scope','started_at':stamp,'ended_at':now(),'status':'succeeded'}], 'trace_id':str(uuid4()),'trace_delivery_status':'disabled'}
                DraftResult.model_validate(result)
                request_hash = digest({'context_id':context['id'],'query_hash':context['query_hash'],
                                       'configuration_hash':CONFIG_HASH,'registry_snapshot_id':str(run['registry_snapshot_id']),
                                       'workflow_run_id':str(lease.run_id)})
                c.execute("INSERT INTO evidence_drafts(id,workspace_id,context_id,request_hash,status,result,registry_required,workflow_run_id,audit) VALUES(%s,%s,%s,%s,'queued',%s,true,%s,%s)",
                          (identity,self.settings.workspace_id,context_id,request_hash,Jsonb(result),lease.run_id,Jsonb(self._audit(result))))
                assessment=registry._build_assessment(c,snapshot['dataset_id'],identity,context['id'],[m['document_id'] for m in mappings],snapshot['payload'],'original_draft',context['snapshot_id'])
                c.execute('INSERT INTO registry_draft_pins(draft_id,workspace_id,snapshot_id,assessment_id,assessment_hash) VALUES(%s,%s,%s,%s,%s)',
                          (identity,self.settings.workspace_id,run['registry_snapshot_id'],assessment['id'],digest(assessment)))
        result = self.get(identity)
        if result['context_id'] != context['id']:
            raise RetrievalError('FILTER_SCOPE_MISMATCH')
        return result

    def _audit(self,result):
        return {k:result[k] for k in ('id','context_id','search_id','snapshot_id','configuration_hash','created_at','finished_at','status','answer_status','model','revision','usage','stages','trace_id','trace_delivery_status')}

    def _save(self,result):
        DraftResult.model_validate(result)
        with self.store.connect() as c:
            c.execute('UPDATE evidence_drafts SET status=%s,result=%s,audit=%s WHERE id=%s AND workspace_id=%s',(result['status'],Jsonb(result),Jsonb(self._audit(result)),result['id'],self.settings.workspace_id))
            if result['status']=='failed' and not result['usage']['uncertain']:
                c.execute("UPDATE evidence_reservations SET state='settled',actual_usd=%s WHERE workspace_id=%s AND draft_id=%s",
                          (result['usage']['estimated_generation_usd'],self.settings.workspace_id,result['id']))

    def _trace(self,result):
        if self.tracer and hasattr(self.tracer,'record_evidence'):
            try: result['trace_delivery_status']=self.tracer.record_evidence(result,self.settings.workspace_id,result['stages'])
            except Exception: result['trace_delivery_status']='failed'


    def _invoke(self, result, baseline, mappings, stage, payload, deadline):
        from .proposals import Extraction, Draft, Support
        schema={'extract':Extraction,'draft':Draft,'support':Support,'repair':Draft,'recheck':Support}[stage]
        stage_name={'extract':'extract_evidence','draft':'draft_answer','support':'verify_citations','repair':'repair','recheck':'recheck'}[stage]
        if time.monotonic()+20 > deadline: raise ValueError('deadline exceeded')
        prompt=json.dumps(payload,ensure_ascii=False,separators=(',',':'))
        if len(prompt.encode())>30000: raise ValueError('input too large')
        if self.context.get(result['context_id'])!=baseline or self.store.selected_mappings(baseline)!=mappings: raise ValueError('scope changed')
        event={'stage':stage_name,'started_at':now(),'ended_at':None,'status':'running'}
        result['stages'].append(event);self._save(result)
        callid=uuid4()
        with self.store.connect() as c:
            c.execute("INSERT INTO evidence_call_reservations(id,workspace_id,draft_id,stage,reserved_usd,state) VALUES(%s,%s,%s,%s,.039,'uncertain')",(callid,self.settings.workspace_id,result['id'],stage_name))
            c.execute("UPDATE evidence_reservations SET state='uncertain' WHERE workspace_id=%s AND draft_id=%s",(self.settings.workspace_id,result['id']))
        result['usage']['generation_calls']+=1;result['usage']['uncertain']=True;self._save(result)
        response,usage=self.generator.call(stage,prompt,schema.model_json_schema())
        if any(type(usage.get(k)) is not int or usage[k]<0 for k in ('input_tokens','output_tokens')) or usage['output_tokens']>2000 or usage['input_tokens']>40000: raise ValueError('invalid usage')
        cost=(usage['input_tokens']*.75+usage['output_tokens']*4.5)/1000000
        with self.store.connect() as c:
            c.execute("UPDATE evidence_call_reservations SET state='settled',actual_usd=%s WHERE id=%s",(cost,callid))
            c.execute("UPDATE evidence_reservations SET state='reserved' WHERE workspace_id=%s AND draft_id=%s",(self.settings.workspace_id,result['id']))
        result['usage']['input_tokens']+=usage['input_tokens'];result['usage']['output_tokens']+=usage['output_tokens']
        result['usage']['estimated_generation_usd']+=cost;result['usage']['uncertain']=False
        self._save(result)
        if self.context.get(result['context_id'])!=baseline or self.store.selected_mappings(baseline)!=mappings: raise ValueError('scope changed')
        value=schema.model_validate(response).model_dump(mode='json')
        event.update(ended_at=now(),status='succeeded');self._save(result)
        return value

    def _history(self,result,revision,stage,payload):
        with self.store.connect() as c:
            c.execute('INSERT INTO evidence_stage_history(id,workspace_id,draft_id,revision,stage,payload) VALUES(%s,%s,%s,%s,%s,%s)',(uuid4(),self.settings.workspace_id,result['id'],revision,stage,Jsonb(payload)))

    def _claims(self, proposal, records, revision):
        from .contracts import Claim, Citation
        record_map={r['evidence']['id']:r for r in records}
        claims=[];citations=[]; errors=[]; index_ids={}
        for index,item in enumerate(proposal['claims']):
            ids=item['evidence_ids']
            if not ids or len(ids)>8 or len(set(ids))!=len(ids) or any(i not in record_map for i in ids):
                errors.append('evidence_missing');continue
            claim_id=str(uuid4()); cite_ids=[]
            for identity in ids:
                record=record_map[identity];m=record['mapping']; cite_id=str(uuid4());cite_ids.append(cite_id)
                citation={'id':cite_id,'claim_id':claim_id,'claim_revision':revision,'document_id':m['document_id'],'version_id':m['version_id'],
                          'metadata_revision_id':m['metadata_revision_id'],'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],
                          'source_start':record['source_start'],'source_end':record['source_end'],'quote':record['quote'],'title':m['title'],'doi':m['doi'],
                          'canonical_url':m['canonical_url'],'coverage':m['coverage'],'identity_check':'passed','location_check':'passed',
                          'numeric_check':'not_applicable','support_check':'unknown','rationale':'Support has not yet been checked.',
                          'checked_at':now(),'checker_version':CHECKER_VERSION}
                Citation.model_validate(citation);citations.append(citation)
            claim={'id':claim_id,'revision':revision,'claim_text':item['claim_text'],'evidence_ids':ids,'citation_ids':cite_ids,
                   'verification_status':'unresolved','checks':[],'limitations':item['limitations'],'count_summary_ids':[]}
            Claim.model_validate(claim);claims.append(claim);index_ids[index]=claim_id
        if len(citations)>24: raise ValueError('too many citations')
        return claims,citations,errors,index_ids

    def _support_request(self,mappings,claims,citations,records):
        by_id={c['id']:c for c in citations}; record_map={r['evidence']['id']:r for r in records}
        from .verifier import locate
        requests=[];sources=[];source_indexes={}
        for claim in claims:
            if len(claim['evidence_ids'])!=len(claim['citation_ids']): raise ValueError('invalid citation association')
            for evidence_id,citation_id in zip(claim['evidence_ids'],claim['citation_ids']):
                cite=by_id[citation_id];record=record_map[evidence_id];mapping=record['mapping']
                if mapping not in mappings or any(cite[key]!=record[key] for key in ('quote','source_start','source_end')):
                    raise ValueError('invalid citation association')
                if cite['coverage']!=mapping['coverage'] or not locate(mapping,cite['chunk_id'],cite['source_span_id'],cite['source_start'],cite['source_end'],cite['quote']):
                    raise ValueError('invalid citation locator')
                key=(mapping['chunk_id'],mapping['source_span_id'],mapping['source_start'],mapping['source_end'],mapping['role'])
                if key not in source_indexes:
                    source_indexes[key]=len(sources)
                    sources.append({'chunk_id':mapping['chunk_id'],'source_span_id':mapping['source_span_id'],
                                    'source_start':mapping['source_start'],'source_end':mapping['source_end'],
                                    'source_excerpt':mapping['span_text'][mapping['source_start']:mapping['source_end']],
                                    'coverage':mapping['coverage'],'role':mapping['role']})
                requests.append({'claim_id':claim['id'],'citation_id':citation_id,'claim_text':claim['claim_text'],
                                 'quote':cite['quote'],'source_start':cite['source_start'],'source_end':cite['source_end'],
                                 'coverage':cite['coverage'],'source_index':source_indexes[key]})
        return {'sources':sources,'claims':requests}

    def _apply_support(self,claims,citations,records,payload,response):
        from .verifier import verify_claim
        by_id={c['id']:c for c in citations}; record_map={r['evidence']['id']:r for r in records}
        requests=payload['claims']
        verdicts={}
        for item in response['verdicts']:
            pair=(item['claim_id'],item['citation_id'])
            if pair in verdicts or pair not in {(x['claim_id'],x['citation_id']) for x in requests}: raise ValueError('invalid verdict')
            verdicts[pair]=item
        for claim in claims:
            checked=[]
            for evidence_id,citation_id in zip(claim['evidence_ids'],claim['citation_ids']):
                cite=by_id[citation_id]; record=record_map[evidence_id]
                verdict=verdicts.get((claim['id'],citation_id),{'support':'unknown','rationale':'No support verdict was returned.'})
                cite['support_check']=verdict['support'];cite['rationale']=verdict['rationale'];cite['checked_at']=now()
                item={'quote':cite['quote'],'quantitative_extraction_eligible':record['mapping']['quantitative_extraction_eligible']}
                check=verify_claim(claim['claim_text'],[item],verdict['support'],checker_version=CHECKER_VERSION)
                cite['numeric_check']='failed' if 'numeric_failed' in check['checks'] else 'passed' if 'numeric_passed' in check['checks'] else 'not_applicable'
                checked.append((item,verdict['support']))
            overall='supported' if checked and all(v=='supported' for _,v in checked) else 'unsupported' if any(v=='unsupported' for _,v in checked) else 'unknown'
            check=verify_claim(claim['claim_text'],[x for x,_ in checked],overall,checker_version=CHECKER_VERSION)
            # Each citation must pass independently, including its own numeric relationship.
            if any(by_id[i]['numeric_check']=='failed' for i in claim['citation_ids']): check['status']='unresolved';check['checks'].append('numeric_failed')
            claim['verification_status']=check['status'];claim['checks']=['identity_passed','location_passed']+list(dict.fromkeys(check['checks']))

    def _verify(self,result,baseline,mappings,claims,citations,records,stage,deadline):
        payload=self._support_request(mappings,claims,citations,records)
        if not payload['claims']: return
        response=self._invoke(result,baseline,mappings,stage,payload,deadline)
        self._apply_support(claims,citations,records,payload,response)

    def process(self,identity,question):
        with self.store.connect() as c:
            row=c.execute("""UPDATE evidence_drafts SET status='running',result=jsonb_set(result,'{status}','"running"',false)
                WHERE id=%s AND workspace_id=%s AND status='queued' AND workflow_run_id IS NULL RETURNING result,audit""",
                (identity,self.settings.workspace_id)).fetchone()
            if not row:
                return
            if not row['result']:
                # A revoked or already purged source reached the worker before any call.
                audit=row['audit']
                audit.update(status='failed',answer_status='insufficient',finished_at=now())
                c.execute("UPDATE evidence_drafts SET status='failed',audit=%s WHERE id=%s AND workspace_id=%s",
                          (Jsonb(audit),identity,self.settings.workspace_id))
                c.execute("UPDATE evidence_reservations SET state='settled',actual_usd=0 WHERE workspace_id=%s AND draft_id=%s AND state='reserved'",
                          (self.settings.workspace_id,identity))
                return
        result=row['result']
        deadline=time.monotonic()+120
        try:
            self.get(identity)
            baseline=self.context.get(result['context_id'])
            if input_hash(question)!=baseline['query_hash']: raise ValueError('question changed')
            mappings=self.store.selected_mappings(baseline)
            payload={'question':question,'mappings':[{'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end'],'text':m['span_text'][m['source_start']:m['source_end']]} for m in mappings]}
            response=self._invoke(result,baseline,mappings,'extract',payload,deadline)
            provenance={'context_id':result['context_id'],'search_id':result['search_id'],'snapshot_id':result['snapshot_id'],
                        'configuration_hash':result['configuration_hash'],'model':MODEL,'prompt_hash':CONFIG['prompt_hash'],
                        'selected_locators':[{'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end']} for m in mappings]}
            self._history(result,1,'extraction_proposal',{**provenance,'proposal':response})
            records,outcomes=extract_records_diagnostic(response['items'],mappings)
            self._history(result,1,'extraction_checked',{**provenance,'outcomes':outcomes})
            rejected=sum(item['code']!='accepted' for item in outcomes)
            result['evidence']=[r['evidence'] for r in records]
            if rejected: result['warnings'].append('Some proposed evidence was rejected.')
            if records:
                evidence=[{**r['evidence'],'quote':r['quote']} for r in records]
                proposal=self._invoke(result,baseline,mappings,'draft',{'question':question,'evidence':evidence},deadline)
                claims,citations,errors,index_ids=self._claims(proposal,records,1)
                self._history(result,1,'draft_proposal',{'proposal':proposal,'claims':claims,'citations':citations,'evidence':result['evidence']})
                self._verify(result,baseline,mappings,claims,citations,records,'support',deadline)
                self._history(result,1,'draft_verified',{'claims':claims,'citations':citations,'evidence':result['evidence']})
                if errors or any(c['verification_status']=='unresolved' for c in claims):
                    with self.store.connect() as c:
                        c.execute('INSERT INTO evidence_draft_revisions(id,workspace_id,draft_id,revision,payload) VALUES(%s,%s,%s,1,%s)',(uuid4(),self.settings.workspace_id,identity,Jsonb({'claims':claims,'citations':citations})))
                    errors+=list({check for claim in claims if claim['verification_status']=='unresolved' for check in claim['checks']})
                    proposal=self._invoke(result,baseline,mappings,'repair',{'question':question,'evidence':evidence,'errors':errors},deadline)
                    claims,citations,errors,index_ids=self._claims(proposal,records,2)
                    result['revision']=2
                    self._history(result,2,'repair_proposal',{'proposal':proposal,'claims':claims,'citations':citations,'evidence':result['evidence']})
                    self._verify(result,baseline,mappings,claims,citations,records,'recheck',deadline)
                    self._history(result,2,'repair_verified',{'claims':claims,'citations':citations,'evidence':result['evidence']})
                result['claims']=claims;result['citations']=citations
                result['limitations']=proposal['limitations'][:19];result['unanswered_questions']=proposal['unanswered_questions']
                if len(proposal['limitations'])>19: result['warnings'].append('Some proposed limitations were omitted to preserve the output limit.')
                for conflict in proposal['conflicts']:
                    indexes=conflict['claim_indexes']
                    if any(type(i) is not int or i not in index_ids for i in indexes):
                        warning='A proposed conflict was rejected because a referenced claim was unavailable.'
                        if warning not in result['warnings']: result['warnings'].append(warning)
                        continue
                    result['conflicts'].append({'claim_ids':[index_ids[i] for i in indexes],'summary':conflict['summary']})
                if errors: result['warnings'].append('Some proposed claims were rejected.')
                count=sum(c['verification_status']=='supported' for c in claims)
                final_answer_status='supported' if claims and count==len(claims) and not result['unanswered_questions'] and not result['conflicts'] else 'partial' if count else 'insufficient'
            else:
                final_answer_status='insufficient'
                result['warnings'].append('No usable evidence was extracted from the selected context.')
            result['limitations'].append(GENERATED_NOTICE)
            final_started=now()
            result['stages'].append({'stage':'finalize','started_at':final_started,'ended_at':None,'status':'running'})
            self._save(result)
            if self.context.get(result['context_id'])!=baseline or self.store.selected_mappings(baseline)!=mappings: raise ValueError('scope changed')
            result['stages'][-1].update(status='succeeded',ended_at=now())
            result['status']='completed';result['answer_status']=final_answer_status;result['finished_at']=now()
            with self.store.connect() as c:
                c.execute("UPDATE evidence_reservations SET state='settled',actual_usd=%s WHERE workspace_id=%s AND draft_id=%s",(result['usage']['estimated_generation_usd'],self.settings.workspace_id,identity))
                c.execute('INSERT INTO evidence_draft_revisions(id,workspace_id,draft_id,revision,payload) VALUES(%s,%s,%s,%s,%s)',(uuid4(),self.settings.workspace_id,identity,result['revision'],Jsonb({'claims':result['claims'],'citations':result['citations'],'evidence':result['evidence']})))
            self._trace(result);self._save(result)
        except Exception:
            result['status']='failed';result['answer_status']='insufficient';result['finished_at']=now()
            result['warnings'].append('Draft generation did not complete.')
            if result['stages'][-1]['status']=='running': result['stages'][-1].update(ended_at=now(),status='failed')
            if result['stages'][-1]['stage']!='finalize':
                stamp=now();result['stages'].append({'stage':'finalize','started_at':stamp,'ended_at':stamp,'status':'failed'})
            self._trace(result);self._save(result)
