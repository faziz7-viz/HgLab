"""Assessment-bound graph views and immutable query-result sidecars."""
import time
from datetime import datetime, timezone
from uuid import uuid4
from psycopg.types.json import Jsonb
from app.registry.service import RegistryService
from app.retrieval.providers import RetrievalError
from app.retrieval.service import now
from .manifest import build_manifest, digest
from .provider import GraphProvider
from .store import enqueue_snapshot, event_wire
from .deadline import bounded, check, source_phase

class GraphService:
    def __init__(self, settings, registry=None, provider=None):
        self.settings=settings; self.registry=registry or RegistryService(settings)
        self.provider=provider or GraphProvider(settings)

    def _basis(self,c,assessment_id):
        with source_phase(): return self._basis_phase(c,assessment_id)

    def _basis_phase(self,c,assessment_id):
        exists=c.execute('SELECT id FROM registry_assessments WHERE id=%s AND workspace_id=%s',(assessment_id,self.settings.workspace_id)).fetchone()
        if not exists: raise RetrievalError('NOT_FOUND')
        try:
            assessment=self.registry._get_assessment(c,assessment_id)
            detail=self.registry._snapshot_detail(c,assessment['evidence_registry_snapshot_id'])
        except RetrievalError:
            raise RetrievalError('GRAPH_SOURCE_UNAVAILABLE') from None
        dataset=c.execute('SELECT * FROM registry_datasets WHERE id=%s AND workspace_id=%s',(assessment['dataset_id'],self.settings.workspace_id)).fetchone()
        if not dataset: raise RetrievalError('GRAPH_SOURCE_UNAVAILABLE')
        scoped=build_manifest(detail,assessment['document_ids'],dataset['kind'])
        return assessment,detail,dataset,scoped

    def _labels(self,detail,scoped):
        records={r['id']:r for r in detail['records']}; assertions=detail['assertions']
        labels={}
        for n in scoped['nodes']:
            r=records.get(n['id']); d=r['data'] if r else {}
            if n['type']=='Document': label=next((a.get('title') for a in assertions if a['document_id']==n['id'] and a.get('title')), 'Document')
            elif n['type'] in ('Study','Analysis'): label=d.get('label') or n['type']
            elif n['type']=='Cohort': label=d.get('canonical_name') or 'Cohort'
            else:
                analysis=records.get(d.get('analysis_id'),{}).get('data',{}).get('label','Analysis')
                label=d.get('subset_label') or f'Cohort use — {analysis}'
            labels[n['id']]=label
        return labels

    def _status(self,c,assessment_id):
        started=time.monotonic(); assessment,detail,dataset,scoped=self._basis(c,assessment_id)
        event=c.execute('SELECT * FROM graph_events WHERE workspace_id=%s AND snapshot_id=%s AND projection_version=%s',(self.settings.workspace_id,assessment['evidence_registry_snapshot_id'],'m10-v1')).fetchone()
        history=c.execute('SELECT payload FROM graph_results WHERE workspace_id=%s AND assessment_id=%s ORDER BY created_at DESC,id DESC LIMIT 21',(self.settings.workspace_id,assessment_id)).fetchall()
        warnings=[]
        if len(history)>20: warnings.append('Older saved query results omitted; retrieve them by ID.')
        labels=self._labels(detail,scoped)
        roots={key:[{'id':n['id'],'label':labels[n['id']]} for n in scoped['nodes'] if n['type']==typ][:200] for key,typ in [('shared_resource','Cohort'),('overlap','CohortUse'),('meta_membership','Analysis')]}
        state='unprepared'; reason='Prepare the projection to query relationships.'; revision=None
        if event:
            state={'pending':'pending','processing':'pending','failed':'failed','completed':'unavailable'}[event['status']]
            reason={'pending':'Projection is pending.','processing':'Projection is processing.','failed':'Projection attempt failed.','completed':'Projection is unavailable.'}[event['status']]
            if event['status']=='completed':
                receipt=c.execute('SELECT * FROM graph_receipts WHERE event_id=%s',(event['id'],)).fetchone()
                try:
                    expected=build_manifest(detail,{a['document_id'] for a in detail['assertions']},dataset['kind'])
                    if not receipt or receipt['target_revision']!=assessment['registry_revision'] or digest(receipt['manifest'])!=receipt['manifest_hash'] or receipt['manifest']!=expected: raise ValueError()
                    check(9)
                    actual=self.provider.read(self.settings.workspace_id,dataset['id'],assessment['evidence_registry_snapshot_id'],assessment['registry_revision'])
                    if actual != receipt['manifest']: raise ValueError()
                    # Recheck all source and assessment bindings after the graph read.
                    _,_,dataset,scoped_after=self._basis(c,assessment_id)
                    if scoped_after!=scoped: raise ValueError()
                    if time.monotonic()-started>=30: raise TimeoutError()
                    revision=assessment['registry_revision']; state='ready'; reason=None
                    if dataset['revision']!=assessment['registry_revision']:
                        state='stale'; reason='The registry has advanced; this is a historical projection.'
                except RetrievalError: raise
                except Exception: pass
        return {'saved_results':[{'id':r['payload']['id'],'template':r['payload']['template'],'root_ids':r['payload']['root_ids'],'created_at':r['payload']['created_at']} for r in history[:20]],
                'assessment_id':str(assessment_id),'dataset':{'id':str(dataset['id']),'kind':dataset['kind'],'label':dataset['label']},
                'evidence_registry_snapshot_id':assessment['evidence_registry_snapshot_id'],'registry_revision':assessment['registry_revision'],
                'current_registry_revision':dataset['revision'],'projection_revision':revision,'state':state,'reason':reason,
                'event':event_wire(event),'roots':roots,'warnings':warnings},(assessment,detail,dataset,scoped)

    @bounded
    def status(self,assessment_id):
        with self.registry.store.connect() as c: return self._status(c,assessment_id)[0]

    @bounded
    def enqueue(self,assessment_id,key):
        with self.registry.store.connect() as c:
            c.execute("SET LOCAL lock_timeout = '3s'")
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:graph-key:{key}',))
            assessment,detail,dataset,scoped=self._basis(c,assessment_id)
            previous=c.execute('SELECT * FROM graph_event_keys WHERE workspace_id=%s AND key=%s',(self.settings.workspace_id,key)).fetchone()
            if previous and str(previous['assessment_id'])!=str(assessment_id): raise RetrievalError('GRAPH_CONFLICT')
            event=enqueue_snapshot(c,self.settings.workspace_id,detail['snapshot'])
            if not previous: c.execute('INSERT INTO graph_event_keys(workspace_id,key,assessment_id,event_id) VALUES(%s,%s,%s,%s)',(self.settings.workspace_id,key,assessment_id,event['id']))
            status,_=self._status(c,assessment_id)
            due=event['next_attempt_at'] is None or event['next_attempt_at']<=datetime.now(timezone.utc)
            if event['attempt']<3 and due and (event['status']=='failed' or (event['status']=='completed' and status['state']=='unavailable')):
                event=c.execute("UPDATE graph_events SET status='pending',next_attempt_at=NULL,last_error=NULL WHERE id=%s RETURNING *",(event['id'],)).fetchone()
                status['event']=event_wire(event); status['state']='pending'; status['reason']='Projection is pending.'
            return {'event':event_wire(event),'status':status}

    @bounded
    def query(self,value,key):
        request=value.model_dump(mode='json'); request_hash=digest(request)
        with self.registry.store.connect() as c:
            c.execute("SET LOCAL lock_timeout = '3s'")
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:graph-result-key:{key}',))
            prior=c.execute('SELECT * FROM graph_results WHERE workspace_id=%s AND key=%s',(self.settings.workspace_id,key)).fetchone()
            if prior:
                if prior['request_hash']!=request_hash: raise RetrievalError('GRAPH_CONFLICT')
                return self._saved(c,prior)
            # Serialize per-assessment count and sidecar insertion.
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:graph-result-assessment:{value.assessment_id}',))
            if c.execute('SELECT count(*) AS n FROM graph_results WHERE workspace_id=%s AND assessment_id=%s',(self.settings.workspace_id,value.assessment_id)).fetchone()['n']>=200: raise RetrievalError('GRAPH_LIMIT_REACHED')
            status,(assessment,detail,dataset,scoped)=self._status(c,value.assessment_id)
            roots=[str(x) for x in value.root_ids]
            required={'shared_resource':('Cohort',1),'overlap':('CohortUse',2),'meta_membership':('Analysis',1)}
            typ,count=required[value.template]
            node_map={n['id']:n for n in scoped['nodes']}
            if len(roots)!=count or len(set(roots))!=count or any(i not in node_map or node_map[i]['type']!=typ for i in roots): raise RetrievalError('INVALID_REQUEST')
            selected=set(roots); edges=[]
            if status['state'] in ('ready','stale'):
                try:
                    check(9)
                    ids, paths_truncated=self.provider.query(self.settings.workspace_id,dataset['id'],assessment['evidence_registry_snapshot_id'],value.template,roots,list(node_map))
                except Exception: raise RetrievalError('GRAPH_UNAVAILABLE') from None
                candidates={e['id']:e for e in scoped['edges']}
                if not ids.issubset(candidates): raise RetrievalError('GRAPH_UNAVAILABLE')
                edges=[candidates[i] for i in ids]
                # Reconcile again after traversal; a changed graph never yields cached readiness.
                after,_=self._status(c,value.assessment_id)
                if after['state'] not in ('ready','stale'):
                    status=after; edges=[]; selected=set()
                else:
                    status=after
                    selected.update(x for e in edges for x in (e['source'],e['target']))
            else: selected=set()
            ordered=([x for x in roots if x in selected]+sorted(selected-set(roots)))
            truncated=len(ordered)>value.max_nodes or len(edges)>200 or (status['state'] in ('ready','stale') and paths_truncated)
            kept=set(ordered[:value.max_nodes]); edges=sorted((e for e in edges if e['source'] in kept and e['target'] in kept),key=lambda x:x['id'])[:200]
            labels=self._labels(detail,scoped); records_by_id={r['id']:r for r in detail['records']}
            nodes=[]
            for identity in ordered[:value.max_nodes]:
                n=node_map[identity]; record=records_by_id.get(identity)
                nodes.append({**n,'label':labels[identity],'review_status':record['status'] if record else 'source_eligible',
                              'missingness':record['data'].get('missingness',[]) if record else []})
            relevant={n['id'] for n in nodes if n['id'] in records_by_id}|{e['record_id'] for e in edges}
            records=[records_by_id[i] for i in sorted(relevant)]
            assertion_ids={i for r in records for i in r['source_assertion_ids']}
            assertions=[a for a in detail['assertions'] if a['id'] in assertion_ids and a['document_id'] in assessment['document_ids']]
            reviews=[r['latest_review'] for r in records if r['latest_review']]
            state='truncated' if truncated and status['state']=='ready' else status['state']
            explanation=('Overlap not fully assessed. '+(status['reason'] or 'The bounded query was truncated.') if state not in ('ready',) else
                         ('Documented relationships are shown for the saved basis.' if edges else 'No documented relationship in this bounded query; overlap is unknown.'))
            warnings=list(status['warnings'])
            if value.template=='shared_resource': warnings.append('A shared resource is not necessarily the same participants.')
            if value.template=='meta_membership': warnings.append('Membership does not establish independence.')
            if value.template=='overlap': warnings.append('A path is not a new transitive scientific assertion.')
            result={'id':str(uuid4()),'created_at':now(),'assessment_id':str(value.assessment_id),'dataset_id':str(dataset['id']),
                    'evidence_registry_snapshot_id':assessment['evidence_registry_snapshot_id'],'registry_revision':assessment['registry_revision'],
                    'current_registry_revision':status['current_registry_revision'],'projection_revision':status['projection_revision'],
                    'template':value.template,'root_ids':roots,'max_hops':2,'max_nodes':value.max_nodes,'returned_node_count':len(nodes),
                    'nodes':nodes,'edges':edges,'records':records,'assertions':assertions,'reviews':reviews,'state':state,'truncated':truncated,
                    'overlap_assessment':'unassessed','independent_studies':None,'unique_participants':None,'safe_to_sum':False,
                    'explanation':explanation,'warnings':warnings}
            self._basis(c,value.assessment_id)
            check(3)
            import json
            if len(json.dumps(result,ensure_ascii=False).encode())>2_000_000: raise RetrievalError('GRAPH_LIMIT_REACHED')
            c.execute('INSERT INTO graph_results(id,workspace_id,assessment_id,key,request_hash,response_hash,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)',
                      (result['id'],self.settings.workspace_id,value.assessment_id,key,request_hash,digest(result),Jsonb(result)))
            return result

    def _saved(self,c,row):
        result=row['payload']
        if result=={'source_unavailable':True}: raise RetrievalError('GRAPH_SOURCE_UNAVAILABLE')
        assessment,detail,dataset,scoped=self._basis(c,row['assessment_id'])
        request={k:result[k] for k in ('assessment_id','template','root_ids','max_nodes')}
        records={r['id']:r for r in detail['records']}; assertions={a['id']:a for a in detail['assertions']}
        nodes={n['id']:n for n in scoped['nodes']}; edges={e['id']:e for e in scoped['edges']}
        labels=self._labels(detail,scoped)
        invalid=(digest(result)!=row['response_hash'] or digest(request)!=row['request_hash'] or result['id']!=str(row['id'])
            or result['assessment_id']!=str(row['assessment_id']) or result['dataset_id']!=str(dataset['id'])
            or result['evidence_registry_snapshot_id']!=assessment['evidence_registry_snapshot_id']
            or result['registry_revision']!=assessment['registry_revision'] or result['returned_node_count']!=len(result['nodes'])
            or len(result['nodes'])>result['max_nodes'] or len(result['edges'])>200)
        invalid |= any(r['id'] not in records or records[r['id']]!=r for r in result['records'])
        invalid |= any(a['id'] not in assertions or assertions[a['id']]!=a or a['document_id'] not in assessment['document_ids'] for a in result['assertions'])
        invalid |= any(review not in detail['reviews'] for review in result['reviews'])
        invalid |= any(n['id'] not in nodes or any(nodes[n['id']][k]!=n[k] for k in ('id','type','record_revision_id')) or labels[n['id']]!=n['label'] for n in result['nodes'])
        selected={n['id'] for n in result['nodes']}
        expected_records={identity for identity in selected if identity in records}|{e['record_id'] for e in result['edges']}
        invalid |= {r['id'] for r in result['records']} != expected_records
        expected_assertions={a for identity in expected_records for a in records[identity]['source_assertion_ids']}
        invalid |= {a['id'] for a in result['assertions']} != expected_assertions
        expected_reviews={records[i]['latest_review']['id'] for i in expected_records if records[i]['latest_review']}
        invalid |= {r['id'] for r in result['reviews']} != expected_reviews
        invalid |= result['overlap_assessment']!='unassessed' or result['independent_studies'] is not None or result['unique_participants'] is not None or result['safe_to_sum'] is not False
        invalid |= any(e['id'] not in edges or edges[e['id']]!=e or e['source'] not in selected or e['target'] not in selected for e in result['edges'])
        if invalid: raise RetrievalError('GRAPH_SOURCE_UNAVAILABLE')
        return result

    @bounded
    def result(self,identity):
        with self.registry.store.connect() as c:
            row=c.execute('SELECT * FROM graph_results WHERE id=%s AND workspace_id=%s',(identity,self.settings.workspace_id)).fetchone()
            if not row: raise RetrievalError('NOT_FOUND')
            return self._saved(c,row)
