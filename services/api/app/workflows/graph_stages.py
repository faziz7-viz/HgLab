"""Bounded original-assessment graph stage using the canonical M10 service."""
from copy import copy
import time
from uuid import UUID, uuid5, NAMESPACE_URL

from app.graph.contracts import QueryInput
from app.graph.deadline import bounded_seconds
from app.graph.provider import GraphProvider
from app.retrieval.service import digest
from app.retrieval.providers import RetrievalError
from .service import ReviewError


def aggregate_status(current, incoming):
    order={'ready':0,'stale':1,'truncated':2,'unavailable':3}
    if current not in order or incoming not in order:
        raise ValueError('Invalid graph state')
    return max((current,incoming),key=order.__getitem__)


def select_roots(roots):
    selections=[('shared_resource',roots['Cohort'][:1]),('overlap',roots['CohortUse'][:2] if len(roots['CohortUse'])>=2 else []),
                ('meta_membership',roots['Analysis'][:1])]
    omitted={'Cohort':len(roots['Cohort'])-len(selections[0][1]),
             'CohortUse':len(roots['CohortUse'])-len(selections[1][1]),
             'Analysis':len(roots['Analysis'])-len(selections[2][1])}
    return selections,omitted


class _GuardedProvider:
    def __init__(self, provider, lease, deadline):
        self.provider=provider;self.lease=lease;self.deadline=deadline

    def _call(self,name,*args):
        remaining=min(self.lease.guard(),self.deadline-time.monotonic())
        # Leave the driver's bounded connection-acquisition time inside the cap.
        if remaining<=3: raise TimeoutError('Graph deadline')
        method=getattr(self.provider,name)
        result=method(*args,timeout_s=min(5,remaining-3)) if isinstance(self.provider,GraphProvider) else method(*args)
        self.lease.guard()
        if time.monotonic()>=self.deadline: raise TimeoutError('Graph deadline')
        return result

    def read(self,*args): return self._call('read',*args)
    def query(self,*args): return self._call('query',*args)


class GraphStages:
    def __init__(self, graph):
        self.graph=graph

    def check(self, lease, draft_id):
        deadline=time.monotonic()+15
        lease.service.begin_stage(lease,'check_overlap',1)
        remaining=min(lease.guard(),deadline-time.monotonic())
        if remaining<=0: raise ReviewError('RUN_DEADLINE_EXCEEDED')
        try:
            with bounded_seconds(remaining):
                return self._check(lease,draft_id,deadline)
        except TimeoutError:
            # The nested M10 deadline has been reset. The workflow deadline and
            # source/fencing guards still apply to this local fallback write.
            lease.guard()
            run=lease.service.get(lease.run_id)
            with self.graph.registry.store.connect() as c:
                pin=c.execute('SELECT p.assessment_id,d.workflow_run_id FROM registry_draft_pins p JOIN evidence_drafts d ON d.id=p.draft_id AND d.workspace_id=p.workspace_id WHERE p.workspace_id=%s AND p.draft_id=%s',
                              (self.graph.settings.workspace_id,draft_id)).fetchone()
            if not pin or pin['workflow_run_id']!=lease.run_id:
                raise ReviewError('FILTER_SCOPE_MISMATCH')
            stage_hash=digest({'draft_id':str(draft_id),'assessment_id':str(pin['assessment_id'])})
            saved=lease.service.load_stage(lease,'check_overlap',1,stage_hash)
            if saved is not None: return saved
            keys=[uuid5(NAMESPACE_URL,f'{self.graph.settings.workspace_id}:{lease.run_id}:graph:{name}') for name in ('shared_resource','overlap','meta_membership')]
            with self.graph.registry.store.connect() as c:
                rows=c.execute('SELECT id FROM graph_results WHERE workspace_id=%s AND assessment_id=%s AND key=ANY(%s)',
                               (self.graph.settings.workspace_id,pin['assessment_id'],keys)).fetchall()
            saved_results=[]
            for row in rows:
                result=self.graph.result(row['id'])
                if result['assessment_id']!=str(pin['assessment_id']) or result['evidence_registry_snapshot_id']!=str(run['registry_snapshot_id']) or result['registry_revision']!=run['registry_revision']:
                    raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE')
                saved_results.append(result)
            saved_results.sort(key=lambda result:('shared_resource','overlap','meta_membership').index(result['template']))
            output={'assessment_id':str(pin['assessment_id']),'evidence_registry_snapshot_id':str(run['registry_snapshot_id']),
                    'coverage':'unavailable','status':'unavailable','results':[result['id'] for result in saved_results],
                    'warnings':[{'code':'GRAPH_UNAVAILABLE','message':'The graph assessment timed out.','stage':'check_overlap'}],
                    'selected_roots':{result['template']:result['root_ids'] for result in saved_results},'omitted_root_counts':{}}
            return lease.service.complete_stage(lease,'check_overlap',1,stage_hash,output)

    def _check(self, lease, draft_id, deadline):
        with self.graph.registry.store.connect() as c:
            pin=c.execute('SELECT p.assessment_id,d.workflow_run_id FROM registry_draft_pins p JOIN evidence_drafts d ON d.id=p.draft_id AND d.workspace_id=p.workspace_id WHERE p.workspace_id=%s AND p.draft_id=%s',
                          (self.graph.settings.workspace_id,draft_id)).fetchone()
        if not pin or pin['workflow_run_id']!=lease.run_id:
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        stage_hash=digest({'draft_id':str(draft_id),'assessment_id':str(pin['assessment_id'])})
        saved=lease.service.load_stage(lease,'check_overlap',1,stage_hash)
        if saved is not None: return saved
        try:
            with self.graph.registry.store.connect() as c:
                assessment,_,_,manifest=self.graph._basis(c,pin['assessment_id'])
        except RetrievalError:
            raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE') from None
        roots={typ:sorted(n['id'] for n in manifest['nodes'] if n['type']==typ) for typ in ('Cohort','CohortUse','Analysis')}
        base={'assessment_id':str(pin['assessment_id']),'evidence_registry_snapshot_id':assessment['evidence_registry_snapshot_id']}
        if not any(roots.values()):
            output={**base,'coverage':'not_assessable','status':'not_assessed','results':[],
                    'warnings':[{'code':'GRAPH_NOT_ASSESSABLE','message':'No eligible reviewed graph roots are available.','stage':'check_overlap'}]}
            return lease.service.complete_stage(lease,'check_overlap',1,stage_hash,output)
        selections,omitted=select_roots(roots)
        selected={name:ids for name,ids in selections if ids}
        if not selected:
            output={**base,'coverage':'not_assessable','status':'not_assessed','results':[],
                    'warnings':[{'code':'GRAPH_NOT_ASSESSABLE','message':'No eligible reviewed graph roots can be queried.','stage':'check_overlap'}],
                    'selected_roots':{},'omitted_root_counts':omitted}
            return lease.service.complete_stage(lease,'check_overlap',1,stage_hash,output)
        guarded=copy(self.graph);guarded.provider=_GuardedProvider(self.graph.provider,lease,deadline)
        results=[];warnings=[];status='ready';observed=set();coverage='bounded_subset' if any(omitted.values()) else 'available'
        try:
            left=min(lease.guard(),deadline-time.monotonic())
            with bounded_seconds(left):
                projection=guarded.status(pin['assessment_id'])
                lease.guard()
                if projection['state'] not in ('ready','stale'):
                    status='unavailable';observed.add('unavailable');coverage='unavailable'
                else:
                    if projection['state']=='stale':status='stale';observed.add('stale');coverage='bounded_subset'
                    for name,ids in selections:
                        if not ids: continue
                        lease.guard()
                        key=uuid5(NAMESPACE_URL,f'{self.graph.settings.workspace_id}:{lease.run_id}:graph:{name}')
                        result=guarded.query(QueryInput(assessment_id=pin['assessment_id'],template=name,root_ids=[UUID(i) for i in ids],max_nodes=100),key)
                        lease.guard()
                        results.append(result['id'])
                        outcome='unavailable' if result['state'] not in ('ready','stale','truncated') else 'truncated' if result['truncated'] or result['state']=='truncated' else result['state']
                        status=aggregate_status(status,outcome)
                        if outcome!='ready':observed.add(outcome)
                        coverage='unavailable' if status=='unavailable' else 'bounded_subset' if status in ('stale','truncated') or any(omitted.values()) else 'available'
        except RetrievalError as error:
            lease.guard()
            if error.code in ('GRAPH_SOURCE_UNAVAILABLE','REGISTRY_SOURCE_UNAVAILABLE','FILTER_SCOPE_MISMATCH','SNAPSHOT_REVOKED'):
                raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE') from None
            status='unavailable';observed.add('unavailable');coverage='unavailable'
        except (TimeoutError,ValueError):
            lease.guard()
            status='unavailable';observed.add('unavailable');coverage='unavailable'
        for condition in ('unavailable','truncated','stale'):
            if condition in observed:
                code={'unavailable':'GRAPH_UNAVAILABLE','stale':'GRAPH_STALE','truncated':'GRAPH_TRUNCATED'}[condition]
                warnings.append({'code':code,'message':'The graph assessment is incomplete for the saved basis.','stage':'check_overlap'})
        if coverage=='bounded_subset':
            warnings.append({'code':'GRAPH_BOUNDED_SUBSET','message':'Graph queries cover a bounded selection of eligible roots.','stage':'check_overlap'})
        output={**base,'coverage':coverage,'status':status,'results':results,'warnings':warnings,
                'selected_roots':selected,'omitted_root_counts':omitted}
        return lease.service.complete_stage(lease,'check_overlap',1,stage_hash,output)
