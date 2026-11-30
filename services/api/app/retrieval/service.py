"""Durable dense passage diagnostics. PostgreSQL is the text and scope authority."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import time
from urllib.parse import urlsplit
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from psycopg.types.json import Jsonb
from pydantic import ValidationError
from app.chunking.contracts import Chunk, ChunkSet
from app.chunking.service import ChunkingService
from app.chunking.splitter import count_tokens
from app.ingestion.contracts import IngestionError
from .providers import CONFIG, CONFIG_HASH, normalize_input, input_hash, validate_vector, RetrievalError, OpenAIEmbeddings, PineconeIndex
from .responses import Usage, Stage, Snapshot, SearchResult
from .store import DENSE_AUDIT_FIELDS, RetrievalStore

INDEX_TIMEOUT=120
SEARCH_TIMEOUT=30

PRICE={'version':'openai-embedding-2026-10-31','currency':'USD','input_per_million':0.02,'source_url':'https://developers.openai.com/api/docs/models/text-embedding-3-small','checked_at':'2026-10-31','total_status':'partial'}
LOCAL_CODES={'INVALID_REQUEST','INVALID_ORIGIN','NOT_FOUND','IDEMPOTENCY_CONFLICT','SNAPSHOT_NOT_READY','SNAPSHOT_REVOKED','RETRY_NOT_ALLOWED','DENSE_LIMIT_EXCEEDED','DENSE_BUDGET_EXCEEDED','DENSE_STAGE_INCOMPLETE','EMBEDDING_UNCERTAIN','RECONCILIATION_INCOMPLETE','SEARCH_INCOMPLETE','DENSE_UNAVAILABLE'}
PROVIDER_CODES={'provider_not_configured','embedding_configuration_invalid','embedding_input_invalid','embedding_response_invalid','embedding_unavailable','vector_invalid','index_configuration_invalid','index_not_ready','index_unavailable','index_response_invalid','index_request_invalid','provider_response_too_large'}

def now(): return datetime.now(timezone.utc).isoformat()
def digest(value): return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def fingerprint(vector): return digest(validate_vector(vector))
def safe_error(error):
    code=getattr(error,'code','DENSE_STAGE_INCOMPLETE')
    return code if code in LOCAL_CODES | PROVIDER_CODES else 'DENSE_STAGE_INCOMPLETE'
def safe_url(value):
    try:
        parsed=urlsplit(value or '')
        return value if parsed.scheme=='https' and parsed.hostname and not parsed.username and not parsed.password else None
    except ValueError: return None


class RetrievalService:
    def __init__(self,settings,*,embeddings=None,index=None,tracer=None,reconcile_wait=time.sleep):
        self.settings=settings
        self.store=RetrievalStore(settings)
        self.chunks=ChunkingService(settings)
        self.embeddings=embeddings or OpenAIEmbeddings(settings)
        self.index=index or PineconeIndex(settings)
        self.tracer=tracer
        self.reconcile_wait=reconcile_wait

    def _validate_key(self,key):
        try: return UUID(str(key))
        except (ValueError,TypeError,AttributeError): raise RetrievalError('INVALID_REQUEST') from None

    def _load_sets(self,identities, *, frozen=None):
        """Validate complete immutable M04 provenance and current source status."""
        members,all_chunks=[],[]
        try:
            with self.store.connect() as c:
                for identity in sorted(str(i) for i in identities):
                    row=c.execute('SELECT cs.payload, d.metadata_revision_id AS current_revision, d.state AS current_state, mr.metadata AS pinned_metadata FROM chunk_sets cs JOIN documents d ON d.id=cs.document_id AND d.workspace_id=cs.workspace_id JOIN document_metadata_revisions mr ON mr.id=d.metadata_revision_id AND mr.workspace_id=d.workspace_id AND mr.document_id=d.id WHERE cs.workspace_id=%s AND cs.id=%s',(self.settings.workspace_id,identity)).fetchone()
                    if not row: raise RetrievalError('NOT_FOUND')
                    if row['current_state']!='parsed': raise RetrievalError('SNAPSHOT_REVOKED' if frozen else 'DENSE_STAGE_INCOMPLETE')
                    chunk_set=ChunkSet.model_validate(row['payload'])
                    rows=c.execute('SELECT payload FROM chunks WHERE workspace_id=%s AND chunk_set_id=%s ORDER BY ordinal LIMIT 5001',(self.settings.workspace_id,identity)).fetchall()
                    chunks=[Chunk.model_validate(r['payload']) for r in rows]
                    version,spans=self.chunks._source(c,chunk_set.document_id,chunk_set.document_version_id,eligible=True)
                    self.chunks._validate_set(chunk_set,chunks,version,spans,chunk_set.config)
                    member={'document_id':str(chunk_set.document_id),'version_id':str(chunk_set.document_version_id),'metadata_revision_id':str(row['current_revision']),'chunk_set_id':str(chunk_set.id),'title':row['pinned_metadata'].get('title') or 'Untitled source','coverage':chunk_set.coverage,'chunk_count':len(chunks)}
                    if frozen:
                        pinned=next((m for m in frozen['members'] if m['chunk_set_id']==identity),None)
                        if pinned != member: raise RetrievalError('SNAPSHOT_REVOKED')
                    members.append(member)
                    for chunk in chunks:
                        all_chunks.append({'chunk':chunk.model_dump(mode='json'),'member':member,'source_url':safe_url(version.get('source_url')),'metadata':row['pinned_metadata']})
        except (IngestionError,ValidationError):
            raise RetrievalError('SNAPSHOT_REVOKED' if frozen else 'DENSE_STAGE_INCOMPLETE') from None
        if len({m['document_id'] for m in members})!=len(members): raise RetrievalError('INVALID_REQUEST')
        if not all_chunks or len(all_chunks)>5000 or sum(count_tokens(normalize_input(x['chunk']['embedding_input'])) for x in all_chunks)>500000:
            raise RetrievalError('DENSE_LIMIT_EXCEEDED')
        return members,all_chunks

    def options(self):
        with self.store.connect() as c:
            rows=c.execute('SELECT id FROM chunk_sets WHERE workspace_id=%s ORDER BY created_at DESC,id LIMIT 100',(self.settings.workspace_id,)).fetchall()
        options=[]
        for row in rows:
            try:
                members,chunks=self._load_sets([row['id']])
                with self.store.connect() as c:
                    saved=c.execute('SELECT payload FROM chunk_sets WHERE workspace_id=%s AND id=%s',(self.settings.workspace_id,row['id'])).fetchone()['payload']
                options.append({**members[0],'embedding_input_tokens':sum(count_tokens(normalize_input(x['chunk']['embedding_input'])) for x in chunks),'max_tokens':saved['config']['max_tokens'],'overlap_tokens':saved['config']['overlap_tokens'],'created_at':saved['created_at']})
            except RetrievalError: continue
        return {'configured':{'openai':bool(self.settings.openai_api_key),'pinecone':bool(self.settings.pinecone_api_key),'index':bool(self.settings.pinecone_index_name)},'config':CONFIG,'chunk_sets':options,'next_cursor':None,'price':PRICE}

    def _public(self,row):
        self._recover_usage(row['state']['usage'],f'index:{row["id"]}')
        if row['state']['usage']['uncertain']: row['state']['retryable']=False
        return Snapshot.model_validate({**self.store.public_frozen(row),**row['state']}).model_dump(mode='json')

    def get_snapshot(self,identity):
        row=self.store.snapshot(identity)
        # Status refresh must invalidate stale browser passages too. Only ready
        # snapshots are checked here; indexing checkpoints belong to the worker.
        if row['state']['status']=='dense_ready':
            try:
                self._eligible(row)
            except RetrievalError as error:
                if error.code!='SNAPSHOT_REVOKED': raise
            # Return the persisted revocation and any concurrent state update.
            row=self.store.snapshot(identity)
        return self._public(row)

    def list_snapshots(self):
        with self.store.connect() as c:
            rows=c.execute('SELECT id FROM dense_snapshots WHERE workspace_id=%s ORDER BY created_at DESC,id LIMIT 20',(self.settings.workspace_id,)).fetchall()
        return {'items':[self.get_snapshot(row['id']) for row in rows],'next_cursor':None}

    def _accepted(self,identity,reused):
        return {'snapshot':self.get_snapshot(identity),'reused':reused,'status_url':f'/api/v1/corpus-snapshots/{identity}'}

    def submit(self,identities,key):
        key=self._validate_key(key)
        try: identities=[str(UUID(str(i))) for i in identities]
        except (ValueError,TypeError): raise RetrievalError('INVALID_REQUEST') from None
        if not 1<=len(identities)<=20 or len(set(identities))!=len(identities): raise RetrievalError('INVALID_REQUEST')
        request_hash=digest(sorted(identities))
        with self.store.serialized():
            previous=self.store.idempotent('snapshot',key,request_hash)
            if previous: return self._accepted(previous,True)
            members,chunks=self._load_sets(identities)
            configuration_hash=digest({'members':members,'chunk_fingerprints':[(x['chunk']['id'],x['chunk']['embedding_input_hash']) for x in chunks],'embedding':CONFIG_HASH,'index':self.settings.pinecone_index_name})
            with self.store.connect() as c:
                # Close the interval between validating the chunks and publishing
                # their snapshot. A concurrent metadata correction owns the same
                # document row until it has invalidated every older snapshot.
                pinned = {member['document_id']:member['metadata_revision_id'] for member in members}
                current = c.execute("SELECT id,metadata_revision_id FROM documents WHERE workspace_id=%s "
                                    "AND id=ANY(%s::uuid[]) AND state='parsed' ORDER BY id FOR SHARE",
                                    (self.settings.workspace_id, list(pinned))).fetchall()
                if {str(row['id']):str(row['metadata_revision_id']) for row in current} != pinned:
                    raise RetrievalError('SNAPSHOT_REVOKED')
                previous=c.execute('SELECT id FROM dense_snapshots WHERE workspace_id=%s AND configuration_hash=%s',(self.settings.workspace_id,configuration_hash)).fetchone()
                if previous:
                    identity=previous['id']
                else:
                    identity=uuid5(NAMESPACE_URL,f'{self.settings.workspace_id}:dense:{configuration_hash}')
                    frozen={'id':str(identity),'created_at':now(),'config':CONFIG,'configuration_hash':configuration_hash,'members':members,'chunk_count':len(chunks),'max_attempts':3,'trace_id':str(uuid4())}
                    state={'status':'indexing','attempt':0,'retryable':False,'error_code':None,'usage':Usage().model_dump(),'events':[],'trace_delivery_status':'pending' if self.settings.langsmith_enabled else 'disabled'}
                    c.execute('INSERT INTO dense_snapshots(id,workspace_id,configuration_hash,namespace,index_name,frozen) VALUES(%s,%s,%s,%s,%s,%s)',(identity,self.settings.workspace_id,configuration_hash,f'w-{self.settings.workspace_id}-g-{identity}',self.settings.pinecone_index_name,Jsonb(frozen)))
                    c.execute('INSERT INTO dense_snapshot_states(snapshot_id,workspace_id,status,payload) VALUES(%s,%s,%s,%s)',(identity,self.settings.workspace_id,'indexing',Jsonb(state)))
                    for member in members:
                        c.execute('INSERT INTO dense_members(snapshot_id,workspace_id,document_id,version_id,metadata_revision_id,chunk_set_id,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)',(identity,self.settings.workspace_id,member['document_id'],member['version_id'],member['metadata_revision_id'],member['chunk_set_id'],Jsonb(member)))
                self.store.bind_key(c,'snapshot',key,request_hash,identity)
            return self._accepted(identity,bool(previous))

    def _eligible(self,row):
        try:
            if row['index_name']!=self.settings.pinecone_index_name or row['frozen']['config']!=CONFIG: raise RetrievalError('SNAPSHOT_REVOKED')
            _,chunks=self._load_sets([m['chunk_set_id'] for m in row['frozen']['members']],frozen=row['frozen'])
            with self.store.connect() as c:
                members=c.execute('SELECT payload FROM dense_members WHERE workspace_id=%s AND snapshot_id=%s ORDER BY chunk_set_id',(self.settings.workspace_id,row['id'])).fetchall()
            if sorted((r['payload'] for r in members),key=lambda x:x['chunk_set_id']) != sorted(row['frozen']['members'],key=lambda x:x['chunk_set_id']): raise RetrievalError('SNAPSHOT_REVOKED')
            return chunks
        except RetrievalError:
            state=row['state']; state.update(status='revoked',retryable=False,error_code='SNAPSHOT_REVOKED')
            self.store.save_state(row['id'],state)
            raise RetrievalError('SNAPSHOT_REVOKED') from None

    def retry(self,identity):
        with self.store.serialized():
            row=self.store.snapshot(identity)
            state=row['state']
            if state['status']!='failed' or not state['retryable'] or state['attempt']>=3: raise RetrievalError('RETRY_NOT_ALLOWED')
            self._eligible(row)
            state.update(status='indexing',retryable=False,error_code=None)
            self.store.save_state(identity,state)
            return self._accepted(identity,False)

    @contextmanager
    def _stage(self,payload,name,save,**counts):
        event=Stage(id=uuid4(),stage=name,status='running',started_at=now(),counts=counts).model_dump(mode='json')
        payload['events'].append(event)
        save()
        start=time.monotonic()
        try:
            yield event
            event['status']='succeeded'
        except Exception:
            event['status']='failed'
            raise
        finally:
            event.update(ended_at=now(),elapsed_ms=round((time.monotonic()-start)*1000,3))
            save()

    def _preflight_embedding(self):
        if isinstance(self.embeddings,OpenAIEmbeddings):
            value=getattr(self.embeddings.settings,'openai_api_key',None)
            if not value or not (value.get_secret_value() if hasattr(value,'get_secret_value') else value).strip():
                raise RetrievalError('provider_not_configured',retryable=True)

    def _provider_deadline(self,deadline):
        # Actual adapters use this shared operation deadline across their reads,
        # retries, streaming response checks, and per-I/O timeouts.
        for provider in (self.embeddings,self.index):
            if isinstance(provider,(OpenAIEmbeddings,PineconeIndex)): provider.deadline=deadline

    def _check_deadline(self,deadline):
        if deadline is not None and time.monotonic()>=deadline:
            raise RetrievalError('DENSE_STAGE_INCOMPLETE',retryable=True)

    def _same_stored_vector(self,actual,expected):
        # Pinecone stores float32. Permit that quantization without changing the
        # fingerprint of the original validated cache vector in pinned metadata.
        import struct
        actual=validate_vector(actual); expected=validate_vector(expected)
        try: rounded=[struct.unpack('!f',struct.pack('!f',v))[0] for v in expected]
        except (OverflowError,struct.error): return False
        return all(math.isclose(a,b,rel_tol=1e-7,abs_tol=1e-9) for a,b in zip(actual,rounded))

    def _operation_owner(self,operation_key):
        try:
            kind,identity=operation_key.split(':',1)
            column={'index':'snapshot_id','search':'search_id','hybrid_search':'hybrid_search_id'}[kind]
            return column,UUID(identity)
        except (AttributeError,ValueError,KeyError):
            raise RetrievalError('DENSE_STAGE_INCOMPLETE') from None

    def _recover_usage(self,usage,operation_key):
        column,identity=self._operation_owner(operation_key)
        # The fixed internal column comes from the closed mapping above. The
        # ledger is authoritative; never add these totals to a stale checkpoint.
        with self.store.connect() as c:
            row=c.execute(f"""SELECT count(*) AS embedding_calls,
                COALESCE(sum(input_tokens) FILTER (WHERE state='settled'),0) AS input_tokens,
                COALESCE(sum(actual_usd) FILTER (WHERE state='settled'),0) AS estimated_embedding_usd,
                COALESCE(sum(reserved_usd),0) AS reserved_embedding_usd,
                COALESCE(bool_or(state='uncertain'),false) AS uncertain
                FROM dense_reservations WHERE workspace_id=%s AND {column}=%s""",(self.settings.workspace_id,identity)).fetchone()
        usage.update(row)
        if column == 'hybrid_search_id':
            with self.store.connect() as c:
                exists=c.execute("SELECT to_regclass('review_stage_results') AS stages, to_regclass('review_call_budgets') AS budgets").fetchone()
                compatible = (exists['stages'] and exists['budgets'] and c.execute(
                    "SELECT EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass('review_call_budgets') AND attname='input_tokens' AND NOT attisdropped) AS present").fetchone()['present'])
                if compatible:
                    owned=c.execute("""SELECT count(*) AS calls, COALESCE(sum(b.input_tokens),0) AS tokens,
                        COALESCE(sum(b.actual_usd),0) AS actual, COALESCE(sum(b.reserved_usd),0) AS reserved,
                        COALESCE(bool_or(b.actual_usd IS NULL),false) AS uncertain
                        FROM review_call_budgets b JOIN review_stage_results s ON s.workspace_id=b.workspace_id AND s.run_id=b.run_id
                        WHERE s.workspace_id=%s AND s.stage='prepare_retrieval' AND s.payload->>'search_id'=%s AND b.operation='embedding'""",
                        (self.settings.workspace_id,str(identity))).fetchone()
                    usage['embedding_calls']+=owned['calls'];usage['input_tokens']+=owned['tokens']
                    usage['estimated_embedding_usd']+=float(owned['actual']);usage['reserved_embedding_usd']+=float(owned['reserved'])
                    usage['uncertain']=usage['uncertain'] or owned['uncertain']
        return usage

    def _embed(self,texts,usage,operation_key,deadline=None):
        column,owner=self._operation_owner(operation_key)
        self._recover_usage(usage,operation_key)
        # Any unresolved owned call blocks all new batches, even if cache changes
        # would produce a different missing-input batch and operation hash.
        if usage['uncertain']: raise RetrievalError('EMBEDDING_UNCERTAIN')
        normalized=[normalize_input(text) for text in texts]
        hashes=[input_hash(text) for text in normalized]
        unique={h:t for h,t in zip(hashes,normalized)}
        vectors={}
        with self.store.connect() as c:
            rows=c.execute('SELECT input_hash,vector,fingerprint FROM dense_vectors WHERE workspace_id=%s AND config_hash=%s AND input_hash=ANY(%s)',(self.settings.workspace_id,CONFIG_HASH,list(unique))).fetchall()
        for row in rows:
            vector=validate_vector(row['vector'])
            if fingerprint(vector)!=row['fingerprint']: raise RetrievalError('vector_invalid')
            vectors[row['input_hash']]=vector
        usage['cache_hits']+=sum(h in vectors for h in hashes)
        missing=[(h,t) for h,t in unique.items() if h not in vectors]
        batches=[]; batch=[]; tokens=0
        for h,text in missing:
            n=count_tokens(text)
            if n>8191: raise RetrievalError('DENSE_LIMIT_EXCEEDED')
            if batch and (len(batch)>=32 or tokens+n>32768): batches.append(batch); batch=[]; tokens=0
            batch.append((h,text)); tokens+=n
        if batch: batches.append(batch)
        for batch in batches:
            self._check_deadline(deadline)
            self._preflight_embedding()
            tokens=sum(count_tokens(t) for _,t in batch)
            reserved=tokens*PRICE['input_per_million']/1000000
            op=digest({'operation':operation_key,'inputs':[h for h,_ in batch],'config':CONFIG_HASH})
            reservation=uuid4()
            with self.store.connect() as c:
                c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:dense:budget',))
                if column in {'search_id','hybrid_search_id'}:
                    # M05 can initialize independently before the M06 tables and
                    # owner column exist. Only add the cross-milestone check once
                    # the additive hybrid schema is present.
                    hybrid_schema=c.execute("SELECT to_regclass('hybrid_searches') AS relation").fetchone()['relation']
                    if hybrid_schema:
                        query_hashes=[h for h,_ in batch]
                        predicate=(
                            'EXISTS(SELECT 1 FROM hybrid_searches s WHERE s.id=r.hybrid_search_id '
                            'AND s.workspace_id=r.workspace_id AND s.query_hash=ANY(%s))'
                        )
                        parameters=[self.settings.workspace_id,query_hashes]
                        if column=='hybrid_search_id':
                            predicate+=' OR EXISTS(SELECT 1 FROM dense_searches s WHERE s.id=r.search_id AND s.workspace_id=r.workspace_id AND s.query_hash=ANY(%s))'
                            parameters.append(query_hashes)
                        uncertain=c.execute(
                            "SELECT 1 FROM dense_reservations r WHERE r.workspace_id=%s AND r.state='uncertain' AND ("+predicate+') LIMIT 1',
                            parameters,
                        ).fetchone()
                        if uncertain: raise RetrievalError('EMBEDDING_UNCERTAIN')
                    journal_schema=c.execute("SELECT to_regclass('review_call_journal') AS relation").fetchone()['relation']
                    if journal_schema:
                        fingerprints=[digest({'query_hash':h,'config_hash':CONFIG_HASH}) for h,_ in batch]
                        uncertain=c.execute("SELECT 1 FROM review_call_journal WHERE workspace_id=%s AND operation='embedding' AND state='submitted' AND request_hash=ANY(%s) LIMIT 1",(self.settings.workspace_id,fingerprints)).fetchone()
                        if uncertain: raise RetrievalError('EMBEDDING_UNCERTAIN')
                previous=c.execute('SELECT state FROM dense_reservations WHERE workspace_id=%s AND operation_key=%s',(self.settings.workspace_id,op)).fetchone()
                if previous: raise RetrievalError('EMBEDDING_UNCERTAIN')
                from app.context.budget import total as shared_budget_total
                total=shared_budget_total(c,self.settings.workspace_id)
                if total+reserved>5 or usage['reserved_embedding_usd']+reserved>(0.25 if operation_key.startswith(('search:','hybrid_search:')) else 1): raise RetrievalError('DENSE_BUDGET_EXCEEDED')
                # The owner column is selected only by the closed internal mapping.
                # Naming just that column preserves M05 before the M06 migration.
                c.execute(f"INSERT INTO dense_reservations(id,workspace_id,operation_key,{column},reserved_usd,state) VALUES(%s,%s,%s,%s,%s,'uncertain')",(reservation,self.settings.workspace_id,op,owner,reserved))
            self._recover_usage(usage,operation_key)
            response=self.embeddings.embed([t for _,t in batch])
            result=response.get('vectors')
            actual_tokens=response.get('input_tokens')
            if not isinstance(result,list) or len(result)!=len(batch) or type(actual_tokens) is not int or not 0<=actual_tokens<=tokens: raise RetrievalError('embedding_response_invalid')
            checked=[validate_vector(v) for v in result]
            actual=actual_tokens*PRICE['input_per_million']/1000000
            with self.store.connect() as c:
                for (h,_),vector in zip(batch,checked):
                    c.execute('INSERT INTO dense_vectors(workspace_id,input_hash,config_hash,vector,fingerprint) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',(self.settings.workspace_id,h,CONFIG_HASH,Jsonb(vector),fingerprint(vector)))
                    vectors[h]=vector
                c.execute("UPDATE dense_reservations SET state='settled',actual_usd=%s,input_tokens=%s WHERE id=%s AND workspace_id=%s",(actual,actual_tokens,reservation,self.settings.workspace_id))
            self._recover_usage(usage,operation_key)
        return [validate_vector(vectors[h]) for h in hashes]

    def _metadata(self,row,item,vector):
        ch=item['chunk']; member=item['member']
        metadata={'workspace_id':str(self.settings.workspace_id),'generation_id':str(row['id']),'version_id':member['version_id'],'document_id':member['document_id'],'metadata_revision_id':member['metadata_revision_id'],'chunk_set_id':member['chunk_set_id'],'config_hash':CONFIG_HASH,'input_hash':input_hash(ch['embedding_input']),'vector_fingerprint':fingerprint(vector),'chunk_id':ch['id'],'source_type':item['metadata'].get('source_type') or 'unknown','coverage':member['coverage'],'quantitative_extraction_eligible':ch['quantitative_extraction_eligible'],'eligibility_state':'eligible'}
        year=item['metadata'].get('publication_year')
        if type(year) is int: metadata['publication_year']=year
        return metadata

    def _trace(self,row,payload,operation):
        self._recover_usage(payload['usage'],f'index:{row["id"]}' if operation=='index' else f'search:{payload["id"]}')
        if not self.tracer or not hasattr(self.tracer,'record_dense'): return 'disabled'
        record={'id':payload.get('id',str(row['id'])),'trace_id':payload.get('trace_id',row['frozen']['trace_id']),'workspace_id':str(self.settings.workspace_id),'operation':operation,'snapshot_id':str(row['id']),'status':payload.get('status','succeeded'),'created_at':payload.get('created_at',row['frozen']['created_at']),'configuration_hash':row['configuration_hash'],'chunk_count':row['frozen']['chunk_count'],'candidate_count':payload.get('candidate_count',0),'rejected_count':payload.get('rejected_count',0),'error_code':payload.get('error_code'),'usage':payload['usage'],'events':payload['events']}
        if operation=='search': record.update(candidate_ids=[x['chunk_id'] for x in payload['results']],candidate_ranks=[x['rank'] for x in payload['results']])
        try: return self.tracer.record_dense(record)
        except Exception: return 'failed'

    def process_next(self):
        return self._process_pending()

    def process_snapshot(self,snapshot_id):
        """Process only this owned snapshot; busy or terminal targets are a no-op."""
        snapshot_id=self._validate_key(snapshot_id)
        # Reject unknown/foreign targets even when another worker owns the lock.
        # Refetch under ownership below before using any mutable checkpoint.
        self.store.snapshot(snapshot_id)
        return self._process_pending(snapshot_id)

    def _process_pending(self,snapshot_id=None):
        with self.store.serialized(blocking=False) as acquired:
            if not acquired: return False
            if snapshot_id is None:
                with self.store.connect() as c:
                    selected=c.execute("SELECT snapshot_id FROM dense_snapshot_states WHERE workspace_id=%s AND status='indexing' ORDER BY snapshot_id LIMIT 1",(self.settings.workspace_id,)).fetchone()
                if not selected: return False
                snapshot_id=selected['snapshot_id']
            row=self.store.snapshot(snapshot_id); state=row['state']
            if state['status']!='indexing': return False
            deadline=time.monotonic()+INDEX_TIMEOUT
            self._provider_deadline(deadline)
            self._recover_usage(state['usage'],f'index:{row["id"]}')
            if state['attempt']>=3:
                state.update(status='failed',error_code='DENSE_STAGE_INCOMPLETE',retryable=False); self.store.save_state(row['id'],state); return True
            state['attempt']+=1
            save=lambda:self.store.save_state(row['id'],state)
            try:
                with self._stage(state,'validate_scope',save,chunks=row['frozen']['chunk_count']): chunks=self._eligible(row)
                with self._stage(state,'embed',save,inputs=len(chunks)):
                    self._check_deadline(deadline)
                    self._preflight_embedding()
                    self.index.validate_index()
                    vectors=self._embed([x['chunk']['embedding_input'] for x in chunks],state['usage'],f'index:{row["id"]}',deadline)
                records=[{'id':x['chunk']['id'],'values':validate_vector(v),'metadata':self._metadata(row,x,v)} for x,v in zip(chunks,vectors)]
                with self._stage(state,'upsert',save,chunks=len(records)):
                    for start in range(0,len(records),32):
                        self._check_deadline(deadline)
                        response=self.index.upsert(row['namespace'],records[start:start+32])
                        state['usage']['write_units']+=self._units(response,'write_units')
                with self._stage(state,'reconcile',save,expected=len(records)):
                    reconciled=False
                    for poll in range(3):
                        fetched={}
                        for start in range(0,len(records),100):
                            self._check_deadline(deadline)
                            fetched.update(self.index.fetch(row['namespace'],[r['id'] for r in records[start:start+100]]))
                        self._check_deadline(deadline)
                        valid=set(fetched)=={r['id'] for r in records} and self.index.count(row['namespace'])==len(records)
                        if valid:
                            for record in records:
                                saved=fetched[record['id']]
                                if saved.get('id')!=record['id'] or saved.get('metadata')!=record['metadata'] or not self._same_stored_vector(saved.get('values'),record['values']): valid=False; break
                        if valid: reconciled=True; break
                        if poll<2: self.reconcile_wait(0.2*(poll+1))
                    if not reconciled: raise RetrievalError('RECONCILIATION_INCOMPLETE',retryable=True)
                with self._stage(state,'finalize',save,chunks=len(records)):
                    self._check_deadline(deadline)
                    self._eligible(row)
                    state.update(status='dense_ready',retryable=False,error_code=None)
            except Exception as error:
                code=safe_error(error)
                state.update(status='revoked' if code=='SNAPSHOT_REVOKED' else 'failed',error_code=code,retryable=bool(getattr(error,'retryable',False)) and state['attempt']<3 and not state['usage']['uncertain'])
            state['trace_delivery_status']=self._trace(row,state,'index'); save()
            return True

    def _units(self,response,name):
        value=response.get(name,0) if isinstance(response,dict) else 0
        return value if isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and value>=0 else 0

    def get_search(self,identity):
        with self.store.connect() as c:
            row=c.execute('SELECT snapshot_id,result FROM dense_searches WHERE workspace_id=%s AND id=%s',(self.settings.workspace_id,identity)).fetchone()
        if not row: raise RetrievalError('NOT_FOUND')
        snapshot=self.store.snapshot(row['snapshot_id']); chunks=self._eligible(snapshot)
        if snapshot['state']['status']!='dense_ready': raise RetrievalError('SNAPSHOT_NOT_READY')
        if not row['result']: raise RetrievalError('SEARCH_INCOMPLETE')
        result=SearchResult.model_validate(row['result']).model_dump(mode='json')
        self._recover_usage(result['usage'],f'search:{identity}')
        canonical={x['chunk']['id']:x for x in chunks}
        for candidate in result['results']:
            item=canonical.get(candidate['chunk_id'])
            if not item or candidate!=self._candidate(item,candidate['score'],candidate['rank']): raise RetrievalError('SNAPSHOT_REVOKED')
        if result['snapshot_id']!=str(snapshot['id']) or result['configuration_hash']!=snapshot['configuration_hash']: raise RetrievalError('SNAPSHOT_REVOKED')
        return result

    def _candidate(self,item,score,rank):
        chunk=item['chunk']; member=item['member']
        return {'rank':rank,'chunk_id':chunk['id'],'document_id':member['document_id'],'version_id':member['version_id'],'chunk_set_id':member['chunk_set_id'],'title':member['title'],'source_url':item['source_url'],'section_path':chunk['section_path'],'text':chunk['text'],'token_count':chunk['token_count'],'coverage':member['coverage'],'quantitative_extraction_eligible':chunk['quantitative_extraction_eligible'],'score':score}

    def search(self,snapshot_id,question,key):
        key=self._validate_key(key)
        if not isinstance(question,str) or not 1<=len(question)<=2000: raise RetrievalError('INVALID_REQUEST')
        question=normalize_input(question)
        if not question or count_tokens(question)>1000: raise RetrievalError('DENSE_LIMIT_EXCEEDED')
        query_hash=input_hash(question)
        request_hash=digest({'snapshot_id':str(snapshot_id),'query_hash':query_hash})
        with self.store.serialized():
            deadline=time.monotonic()+SEARCH_TIMEOUT
            self._provider_deadline(deadline)
            row=self.store.snapshot(snapshot_id); chunks=self._eligible(row)
            if row['state']['status']!='dense_ready': raise RetrievalError('SNAPSHOT_NOT_READY')
            previous=self.store.idempotent('search',key,request_hash)
            if previous:
                result=self.get_search(previous); result['cached']=True
                return result
            with self.store.connect() as c:
                cached=c.execute('SELECT id FROM dense_searches WHERE workspace_id=%s AND snapshot_id=%s AND query_hash=%s AND result IS NOT NULL ORDER BY created_at DESC LIMIT 1',(self.settings.workspace_id,snapshot_id,query_hash)).fetchone()
            if cached:
                result=self.get_search(cached['id']); result['cached']=True
                with self.store.connect() as c: self.store.bind_key(c,'search',key,request_hash,cached['id'])
                return result
            identity=uuid4()
            payload={'id':str(identity),'snapshot_id':str(snapshot_id),'created_at':now(),'query_hash':query_hash,'configuration_hash':row['configuration_hash'],'cached':False,'results':[],'candidate_count':0,'rejected_count':0,'warnings':[],'usage':Usage().model_dump(),'events':[],'trace_id':str(uuid4()),'trace_delivery_status':'pending' if self.settings.langsmith_enabled else 'disabled'}
            with self.store.connect() as c:
                c.execute('INSERT INTO dense_searches(id,workspace_id,snapshot_id,query_hash) VALUES(%s,%s,%s,%s)',(identity,self.settings.workspace_id,snapshot_id,query_hash))
                self.store.bind_key(c,'search',key,request_hash,identity)
            # Events are committed before each network operation, including failures.
            def save():
                audit={k:payload[k] for k in DENSE_AUDIT_FIELDS}
                with self.store.connect() as c: c.execute('UPDATE dense_searches SET audit=%s WHERE workspace_id=%s AND id=%s',(Jsonb(audit),self.settings.workspace_id,payload['id']))
            try:
                with self._stage(payload,'validate_scope',save,chunks=len(chunks)): self._eligible(row)
                with self._stage(payload,'normalize_query',save,inputs=1): pass
                with self._stage(payload,'embed',save,inputs=1):
                    self._check_deadline(deadline)
                    self._preflight_embedding()
                    self.index.validate_index()
                    vector=self._embed([question],payload['usage'],f'search:{identity}',deadline)[0]
                with self._stage(payload,'retrieve_dense',save):
                    filters={'workspace_id':{'$eq':str(self.settings.workspace_id)},'generation_id':{'$eq':str(row['id'])},'version_id':{'$in':[m['version_id'] for m in row['frozen']['members']]},'eligibility_state':{'$eq':'eligible'}}
                    self._check_deadline(deadline)
                    response=self.index.query(row['namespace'],validate_vector(vector),filters,top_k=40)
                    self._check_deadline(deadline)
                    matches=response.get('matches')
                    if not isinstance(matches,list) or len(matches)>40: raise RetrievalError('index_response_invalid')
                    payload['usage']['read_units']+=self._units(response,'read_units')
                    canonical={x['chunk']['id']:x for x in chunks}; accepted={}; rejected=0
                    with self.store.connect() as c:
                        cached_vectors=c.execute('SELECT input_hash,vector,fingerprint FROM dense_vectors WHERE workspace_id=%s AND config_hash=%s AND input_hash=ANY(%s)',(self.settings.workspace_id,CONFIG_HASH,[input_hash(x['chunk']['embedding_input']) for x in chunks])).fetchall()
                    fingerprints={}
                    for saved_vector in cached_vectors:
                        if fingerprint(saved_vector['vector'])!=saved_vector['fingerprint']: raise RetrievalError('vector_invalid')
                        fingerprints[saved_vector['input_hash']]=saved_vector['fingerprint']
                    for match in matches:
                        if not isinstance(match,dict): rejected+=1; continue
                        identity=match.get('id'); item=canonical.get(identity); score=match.get('score')
                        metadata=match.get('metadata',{})
                        valid=item is not None and isinstance(score,(int,float)) and not isinstance(score,bool) and math.isfinite(score) and -1.000001<=score<=1.000001
                        if valid:
                            expected={'workspace_id':str(self.settings.workspace_id),'generation_id':str(row['id']),'version_id':item['member']['version_id'],'document_id':item['member']['document_id'],'metadata_revision_id':item['member']['metadata_revision_id'],'chunk_set_id':item['member']['chunk_set_id'],'config_hash':CONFIG_HASH,'input_hash':input_hash(item['chunk']['embedding_input']),'chunk_id':identity,'source_type':item['metadata'].get('source_type') or 'unknown','coverage':item['member']['coverage'],'quantitative_extraction_eligible':item['chunk']['quantitative_extraction_eligible'],'eligibility_state':'eligible'}
                            if type(item['metadata'].get('publication_year')) is int: expected['publication_year']=item['metadata']['publication_year']
                            valid=isinstance(metadata,dict) and all(metadata.get(k)==v for k,v in expected.items()) and metadata.get('vector_fingerprint')==fingerprints.get(expected['input_hash']) and expected['input_hash'] in fingerprints
                        if not valid: rejected+=1; continue
                        accepted[identity]=max(accepted.get(identity,-1),max(-1,min(1,float(score))))
                    payload['candidate_count']=len(matches); payload['rejected_count']=rejected
                    if rejected: payload['warnings']=['Some provider candidates were rejected because their scope or values did not match the selected snapshot.']
                    payload['results']=[self._candidate(canonical[i],score,rank) for rank,(i,score) in enumerate(sorted(accepted.items(),key=lambda x:(-x[1],x[0])),1)]
                with self._stage(payload,'finalize',save,candidates=len(payload['results']),rejected=payload['rejected_count']): self._eligible(row)
                payload['trace_delivery_status']=self._trace(row,payload,'search'); save()
                with self.store.connect() as c:
                    state=c.execute('SELECT status FROM dense_snapshot_states WHERE workspace_id=%s AND snapshot_id=%s FOR SHARE',
                                    (self.settings.workspace_id,snapshot_id)).fetchone()
                    if not state or state['status']!='dense_ready':
                        raise RetrievalError('SNAPSHOT_REVOKED')
                    c.execute('UPDATE dense_searches SET result=%s WHERE workspace_id=%s AND id=%s',
                              (Jsonb(payload),self.settings.workspace_id,payload['id']))
                return SearchResult.model_validate(payload).model_dump(mode='json')
            except Exception as error:
                # Preserve safe local stages, but incomplete searches are never reusable.
                payload['trace_delivery_status']=self._trace(row,{**payload,'status':'failed','error_code':safe_error(error)},'search')
                save()
                raise RetrievalError(safe_error(error),retryable=bool(getattr(error,'retryable',False))) from None
