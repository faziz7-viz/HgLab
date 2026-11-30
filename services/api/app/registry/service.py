"""Source-backed registry operations with server-owned review provenance."""
from uuid import UUID, uuid4
from psycopg.types.json import Jsonb
from app.evidence.service import EvidenceService
from app.retrieval.providers import RetrievalError
from app.retrieval.service import now
from .store import RegistryStore
from .sources import resolve_assertion
from app.graph.deadline import check as graph_deadline_check, source_cache

class RegistryService:
    def __init__(self, settings, *, evidence=None):
        self.settings = settings
        self.evidence = evidence or EvidenceService(settings)
        self.store = RegistryStore(settings)

    def _scope(self, draft_id):
        cache=source_cache()
        key=str(draft_id)
        if cache is not None and key in cache: return cache[key]
        graph_deadline_check(7)
        try:
            draft = self.evidence.get(draft_id)
            context = self.evidence.context.get(draft['context_id'])
            result=(draft, context, self.evidence.store.selected_mappings(context))
            if cache is not None: cache[key]=result
            return result
        except RetrievalError as exc:
            if exc.code == 'NOT_FOUND': raise
            raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE') from None

    def create_assertion(self, value):
        with self.store.connect() as c:
            dataset = self.store.research_dataset(c)
            self.store.lock(c,dataset['id'])
            _, _, mappings = self._scope(value.draft_id)
            resolved = resolve_assertion(mappings, value.chunk_id, value.source_span_id, value.quote, value.statement)
            if c.execute('SELECT count(*) AS n FROM registry_assertions WHERE dataset_id=%s',(dataset['id'],)).fetchone()['n'] >= 200: raise RetrievalError('REGISTRY_LIMIT_REACHED')
            result = {'id':str(uuid4()), 'dataset_id':str(dataset['id']), **resolved, 'created_at':now()}
            c.execute('INSERT INTO registry_assertions(id,workspace_id,dataset_id,payload) VALUES(%s,%s,%s,%s)',
                      (result['id'], self.settings.workspace_id, dataset['id'], Jsonb({**result, '_draft_id':str(value.draft_id)})))
        return result

    def _assertions(self, c, dataset_id, ids):
        results = []
        for identity in ids:
            graph_deadline_check(7)
            row = c.execute('SELECT payload FROM registry_assertions WHERE id=%s AND dataset_id=%s AND workspace_id=%s',
                            (identity, dataset_id, self.settings.workspace_id)).fetchone()
            if not row: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
            a = row['payload']
            _, _, mappings = self._scope(a['_draft_id'])
            resolved = resolve_assertion(mappings, a['chunk_id'], a['source_span_id'], a['quote'], a['statement'])
            if any(a[k] != v for k,v in resolved.items()): raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
            results.append(a)
        return results

    def _references(self, kind, data, records, assertions):
        by_id = {r['id']: r for r in records}
        def ref(field, expected):
            identity = data[field]
            if identity not in by_id or by_id[identity]['type'] != expected: raise RetrievalError('INVALID_REQUEST')
        if kind == 'study':
            for identity in data['potential_duplicate_ids']:
                if identity not in by_id or by_id[identity]['type'] != 'study': raise RetrievalError('INVALID_REQUEST')
        if kind == 'document_study':
            ref('study_id','study')
            if not any(a['document_id'] == data['document_id'] for a in assertions): raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        if kind == 'analysis': ref('study_id','study')
        if kind == 'cohort_use': ref('analysis_id','analysis'); ref('cohort_id','cohort')
        if kind == 'overlap_assertion':
            ref('left_cohort_use_id','cohort_use'); ref('right_cohort_use_id','cohort_use')
            if data['relation'] != 'unknown' and not assertions: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
            if data['overlap_n'] is not None:
                import re
                if not any(re.search(r'(?<![\d.])' + re.escape(str(data['overlap_n'])) + r'(?![\d.])', a['quote']) for a in assertions): raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        if kind == 'meta_membership':
            ref('parent_analysis_id','analysis'); ref('member_analysis_id','analysis')
            edges = [(r['data']['parent_analysis_id'],r['data']['member_analysis_id']) for r in records if r['type'] == 'meta_membership']
            pending = [data['member_analysis_id']]; seen = set()
            while pending:
                node = pending.pop()
                if node == data['parent_analysis_id']: raise RetrievalError('INVALID_REQUEST')
                if node not in seen:
                    seen.add(node); pending.extend(b for a,b in edges if a == node)
        for field in ('reported_sample','effect'):
            sample = data.get(field)
            if sample:
                a = next((x for x in assertions if x['id'] == sample['source_assertion_id']), None)
                if not a or any(v not in a['quote'] for k,v in sample.items() if k != 'source_assertion_id' and v is not None):
                    raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')

    def save_record(self, value):
        self._scope(value.draft_id)
        with self.store.connect() as c:
            dataset = self.store.research_dataset(c)
            self.store.lock(c,dataset['id'])
            assertions = self._assertions(c, dataset['id'], value.source_assertion_ids)
            records = self.store.current(c,dataset['id'])
            self._references(value.type,value.data,records,assertions)
            return self.store.append_record(c,dataset['id'],value.record_id,value.expected_revision_id,value.type,value.data,value.source_assertion_ids,value.identity_ambiguity)

    def review(self, value):
        self._scope(value.draft_id)
        with self.store.connect() as c:
            dataset = self.store.research_dataset(c)
            self.store.lock(c,dataset['id'])
            if c.execute('SELECT count(*) AS n FROM registry_reviews WHERE dataset_id=%s',(dataset['id'],)).fetchone()['n'] >= 200: raise RetrievalError('REGISTRY_LIMIT_REACHED')
            records = self.store.current(c,dataset['id'])
            record = next((r for r in records if r['id'] == str(value.record_id)),None)
            if not record or record['revision_id'] != str(value.expected_revision_id): raise RetrievalError('REGISTRY_CONFLICT')
            assertions = self._assertions(c,dataset['id'],record['source_assertion_ids'])
            self._references(record['type'],record['data'],records,assertions)
            if not assertions and not (record['type']=='overlap_assertion' and record['data']['relation']=='unknown'): raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
            if value.method == 'human_attestation' and value.decision == 'accept' and (record['identity_ambiguity'] or (record['type']=='study' and record['data']['potential_duplicate_ids'])): raise RetrievalError('INVALID_REQUEST')
            status = ('human_attested' if value.method == 'human_attestation' else 'agent_assessed') if value.decision == 'accept' else ('uncertain' if value.decision == 'uncertain' else 'rejected')
            review = {'id':str(uuid4()),'record_id':record['id'],'from_revision_id':record['revision_id'], 'result_revision_id':None,
                      'decision':value.decision,'method':value.method,'reviewer_id':'local-human-attested' if value.method == 'human_attestation' else 'local-agent',
                      'reason':value.reason,'created_at':now()}
            # Generate the result identity before serializing either immutable row.
            result_id = str(uuid4())
            review['result_revision_id'] = result_id
            result = self.store.append_record(c,dataset['id'],record['id'],record['revision_id'],record['type'],record['data'],record['source_assertion_ids'],record['identity_ambiguity'],status=status,review=review,revision_id=result_id)
            c.execute('INSERT INTO registry_reviews(id,workspace_id,dataset_id,payload) VALUES(%s,%s,%s,%s)',(review['id'],self.settings.workspace_id,dataset['id'],Jsonb(review)))
            return result

    def _snapshot_detail(self, c, snapshot_id):
        row = c.execute('SELECT payload,dataset_id FROM registry_snapshots WHERE id=%s AND workspace_id=%s',(snapshot_id,self.settings.workspace_id)).fetchone()
        if not row: raise RetrievalError('NOT_FOUND')
        snapshot = row['payload']; dataset_id = row['dataset_id']
        records = []
        for identity in snapshot['record_revision_ids']:
            graph_deadline_check(3)
            revision = c.execute('SELECT payload FROM registry_record_revisions WHERE id=%s AND dataset_id=%s AND workspace_id=%s',(identity,dataset_id,self.settings.workspace_id)).fetchone()
            if not revision: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
            records.append(revision['payload'])
        dataset = c.execute('SELECT kind FROM registry_datasets WHERE id=%s',(dataset_id,)).fetchone()
        for record in records:
            graph_deadline_check(3)
            review = record['latest_review']
            if record['status'] == 'proposed':
                if review is not None: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
                continue
            if not review or review['record_id'] != record['id'] or review['result_revision_id'] != record['revision_id']:
                raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
            saved = c.execute('SELECT payload FROM registry_reviews WHERE id=%s AND dataset_id=%s AND workspace_id=%s',(review['id'],dataset_id,self.settings.workspace_id)).fetchone()
            if not saved or saved['payload'] != review: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
            method = review['method']
            actors = {'agent_assessment':'local-agent','human_attestation':'local-human-attested','fixture_curated':'illustrative-fixture'}
            statuses = {'accept': {'agent_assessment':'agent_assessed','human_attestation':'human_attested','fixture_curated':'fixture_curated'}, 'uncertain': {method:'uncertain'}, 'reject': {method:'rejected'}}
            if method not in actors or review['reviewer_id'] != actors[method] or statuses.get(review['decision'],{}).get(method) != record['status'] or (method=='fixture_curated') != (dataset['kind']=='illustrative') or not review['reason'].strip():
                raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
            if record['status'] == 'human_attested' and (record['identity_ambiguity'] or (record['type']=='study' and record['data']['potential_duplicate_ids'])): raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        assertion_ids = sorted({i for r in records for i in r['source_assertion_ids']})
        assertions = self._assertions(c,dataset_id,assertion_ids) if dataset['kind']=='research' else [r['payload'] for r in c.execute('SELECT payload FROM registry_assertions WHERE dataset_id=%s AND id=ANY(%s)',(dataset_id,[UUID(i) for i in assertion_ids])).fetchall()]
        if dataset['kind'] == 'research':
            by_assertion = {a['id']:a for a in assertions}
            for record in records:
                sources = [by_assertion[i] for i in record['source_assertion_ids']]
                self._references(record['type'],record['data'],records,sources)
                if record['status'] in ('human_attested','agent_assessed') and not sources and not (record['type']=='overlap_assertion' and record['data']['relation']=='unknown'):
                    raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        reviews = [r['latest_review'] for r in records if r['latest_review']]
        return {'snapshot':snapshot,'records':records,'assertions':[{k:v for k,v in a.items() if not k.startswith('_')} for a in assertions],'reviews':reviews}

    def snapshot_detail(self, identity):
        with self.store.connect() as c: return self._snapshot_detail(c,identity)

    def _build_assessment(self, c, dataset_id, draft_id, context_id, document_ids, snapshot, basis, retrieval_snapshot_id):
        from .counting import count_members
        records = self._snapshot_detail(c,snapshot['id'])['records']
        illustrative = basis == 'illustrative'
        values = count_members(records,document_ids,illustrative=illustrative)
        identity = str(uuid4())
        scope = 'illustrative_scenario_documents' if illustrative else 'included_context_documents'
        summaries = []
        labels = {'documents':'documents','identified_studies':'identified studies','analysis_records':'analysis records','cohort_records':'cohort records'}
        for unit in ('documents','identified_studies','analysis_records','cohort_records','unique_participants','independent_studies'):
            row = values[unit]
            reason = ('Unique participants cannot be determined from these records.' if unit=='unique_participants' else
                      'Study independence is not established by these records.' if unit=='independent_studies' else None)
            label = labels.get(unit)
            statement = f"The {'illustrative scenario' if illustrative else 'included context'} contains {row['value']} {label}." if label else None
            summaries.append({'id':str(uuid4()),'assessment_id':identity,'unit':unit,'scope':scope,'document_ids':sorted(set(document_ids)),
                              **row,'overlap_assessment':'unassessed','reason':reason,'method_version':'m09-v1',
                              'snapshot_id':retrieval_snapshot_id,'evidence_registry_snapshot_id':snapshot['id'],'statement':statement})
        assessment = {'id':identity,'dataset_id':str(dataset_id),'draft_id':str(draft_id) if draft_id else None,
                      'context_id':str(context_id) if context_id else None,'snapshot_id':retrieval_snapshot_id,
                      'evidence_registry_snapshot_id':snapshot['id'],'registry_revision':snapshot['revision'],
                      'basis':basis,'document_ids':sorted(set(document_ids)),'summaries':summaries,'created_at':now()}
        c.execute('INSERT INTO registry_assessments(id,workspace_id,dataset_id,draft_id,payload) VALUES(%s,%s,%s,%s,%s)',
                  (identity,self.settings.workspace_id,dataset_id,draft_id,Jsonb(assessment)))
        return assessment

    def assess(self, draft_id, key):
        draft, context, mappings = self._scope(draft_id)
        with self.store.connect() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:registry-key:{key}',))
            prior = c.execute('SELECT * FROM registry_assessment_keys WHERE workspace_id=%s AND key=%s',(self.settings.workspace_id,key)).fetchone()
            if prior:
                if str(prior['draft_id']) != str(draft_id): raise RetrievalError('REGISTRY_CONFLICT')
                return self._get_assessment(c,prior['assessment_id'])
            dataset = self.store.research_dataset(c)
            snapshot = self.store.snapshot(c,dataset['id'])
            result = self._build_assessment(c,dataset['id'],draft_id,context['id'],[m['document_id'] for m in mappings],snapshot,'explicit_reassessment',context['snapshot_id'])
            c.execute('INSERT INTO registry_assessment_keys(workspace_id,key,draft_id,assessment_id) VALUES(%s,%s,%s,%s)',(self.settings.workspace_id,key,draft_id,result['id']))
            return result

    def _get_assessment(self, c, identity):
        graph_deadline_check(7)
        from .counting import count_members
        row = c.execute('SELECT payload FROM registry_assessments WHERE id=%s AND workspace_id=%s',(identity,self.settings.workspace_id)).fetchone()
        if not row: raise RetrievalError('NOT_FOUND')
        result = row['payload']
        if result['draft_id']:
            draft, context, mappings = self._scope(result['draft_id'])
            if result['context_id'] != context['id'] or result['snapshot_id'] != context['snapshot_id'] or result['document_ids'] != sorted({m['document_id'] for m in mappings}): raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        detail = self._snapshot_detail(c,result['evidence_registry_snapshot_id'])
        if detail['snapshot']['dataset_id'] != result['dataset_id'] or detail['snapshot']['revision'] != result['registry_revision']: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        counts = count_members(detail['records'],result['document_ids'],illustrative=result['basis']=='illustrative')
        units = ('documents','identified_studies','analysis_records','cohort_records','unique_participants','independent_studies')
        if [s['unit'] for s in result['summaries']] != list(units) or len({s['id'] for s in result['summaries']}) != 6: raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        labels = {'documents':'documents','identified_studies':'identified studies','analysis_records':'analysis records','cohort_records':'cohort records'}
        illustrative = result['basis']=='illustrative'
        if illustrative != (result['draft_id'] is None) or (illustrative and (result['snapshot_id'] is not None or result['context_id'] is not None)):
            raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        for summary in result['summaries']:
            computed = counts.get(summary['unit'])
            label=labels.get(summary['unit'])
            expected_statement=f"The {'illustrative scenario' if illustrative else 'included context'} contains {computed['value']} {label}." if label else None
            expected_scope='illustrative_scenario_documents' if illustrative else 'included_context_documents'
            if not computed or any(summary[k] != computed[k] for k in ('value','member_ids','unresolved_record_ids')) or summary['assessment_id'] != result['id'] or summary['snapshot_id'] != result['snapshot_id'] or summary['evidence_registry_snapshot_id'] != result['evidence_registry_snapshot_id'] or summary['document_ids'] != result['document_ids'] or summary['scope'] != expected_scope or summary['statement'] != expected_statement or summary['method_version'] != 'm09-v1' or (summary['value'] is None and not summary['reason']):
                raise RetrievalError('REGISTRY_SOURCE_UNAVAILABLE')
        return result

    def get_assessment(self, identity):
        with self.store.connect() as c: return self._get_assessment(c,identity)

    def validate_count(self, value):
        from .counting import validate_count
        return validate_count(self.get_assessment(value.assessment_id),value.text,[str(i) for i in value.count_summary_ids])

    FIXTURES = {
        'duplicate-reports': ('Duplicate reports','Two illustrative reports describe one study.'),
        'multiple-analyses': ('Multiple analyses','One illustrative report describes three analyses.'),
        'meta-analysis': ('Meta-analysis','A parent analysis and two members do not establish independence.'),
        'unknown-overlap': ('Unknown overlap','Two similarly named cohorts have unknown overlap.'),
        'documented-subset': ('Documented subset','Two illustrative cohort uses have a cited subset relationship.'),
        'historical-revision': ('Historical revision','A correction changes the study basis without changing the earlier assessment.'),
    }

    def fixtures(self):
        return {'fixtures':[{'slug':slug,'label':label,'description':description} for slug,(label,description) in self.FIXTURES.items()]}

    def seed_fixture(self, slug):
        if slug not in self.FIXTURES: raise RetrievalError('NOT_FOUND')
        with self.store.connect() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:fixture:{slug}',))
            existing=c.execute("SELECT id FROM registry_datasets WHERE workspace_id=%s AND kind='illustrative' AND slug=%s",(self.settings.workspace_id,slug)).fetchone()
            if not existing:
                dataset_id=uuid4()
                c.execute("INSERT INTO registry_datasets(id,workspace_id,kind,label,slug) VALUES(%s,%s,'illustrative',%s,%s)",(dataset_id,self.settings.workspace_id,'Illustrative only — '+self.FIXTURES[slug][0],slug))
                doc_count={'duplicate-reports':2,'multiple-analyses':1,'meta-analysis':3,'unknown-overlap':2,'historical-revision':2,'documented-subset':1}[slug]
                study_count={'duplicate-reports':1,'multiple-analyses':1,'meta-analysis':3,'unknown-overlap':2,'historical-revision':1,'documented-subset':1}[slug]
                analysis_count={'duplicate-reports':1,'multiple-analyses':3,'meta-analysis':3,'unknown-overlap':2,'historical-revision':2,'documented-subset':2}[slug]
                cohort_count=2 if slug=='unknown-overlap' else 1
                docs=[str(uuid4()) for _ in range(doc_count)]
                labels = {doc: f'Illustrative report {i+1}' for i,doc in enumerate(docs)}
                def add(kind,data,source=0,record=None, proposed=False):
                    def label(identity): return labels.get(identity, identity)
                    if kind == 'study': proposition=f"Synthetic study: {data['label']}."
                    elif kind == 'document_study': proposition=f"{label(data['document_id'])} describes {label(data['study_id'])}."
                    elif kind == 'analysis': proposition=f"{data['label']} is an analysis of {label(data['study_id'])}."
                    elif kind == 'cohort': proposition=f"Synthetic cohort: {data['canonical_name']}."
                    elif kind == 'cohort_use': proposition=f"{label(data['analysis_id'])} uses {label(data['cohort_id'])}; participant overlap is unknown."
                    elif kind == 'meta_membership': proposition=f"{label(data['parent_analysis_id'])} includes {label(data['member_analysis_id'])} as a member; independence is not established."
                    elif kind == 'overlap_assertion': proposition=('The left cohort use is a subset of the right cohort use.' if data['relation']=='subset' else 'Unsupported proposal: the cohort uses are explicitly disjoint.')
                    else: proposition=f"Synthetic {kind} assertion."
                    doc=docs[source%len(docs)]
                    assertion={'id':str(uuid4()),'dataset_id':str(dataset_id),'document_id':doc,'version_id':str(uuid4()),'metadata_revision_id':str(uuid4()),'chunk_id':str(uuid4()),'source_span_id':str(uuid4()),'source_start':0,'source_end':len(proposition),'quote':proposition,'statement':proposition,'title':('Unsupported proposal — illustrative only' if proposed else 'Illustrative fixture — not a publication'),'doi':None,'canonical_url':None,'coverage':'illustrative','created_at':now()}
                    c.execute('INSERT INTO registry_assertions(id,workspace_id,dataset_id,payload) VALUES(%s,%s,%s,%s)',(assertion['id'],self.settings.workspace_id,dataset_id,Jsonb(assertion)))
                    if record is None:
                        record=self.store.append_record(c,dataset_id,None,None,kind,data,[assertion['id']],False)
                    else:
                        record=self.store.append_record(c,dataset_id,record['id'],record['revision_id'],kind,data,[assertion['id']],False)
                    if proposed: return record
                    review={'id':str(uuid4()),'record_id':record['id'],'from_revision_id':record['revision_id'],'result_revision_id':str(uuid4()),'decision':'accept','method':'fixture_curated','reviewer_id':'illustrative-fixture','reason':'Fixed synthetic scenario.','created_at':now()}
                    value=self.store.append_record(c,dataset_id,record['id'],record['revision_id'],kind,data,[assertion['id']],False,status='fixture_curated',review=review,revision_id=review['result_revision_id'])
                    c.execute('INSERT INTO registry_reviews(id,workspace_id,dataset_id,payload) VALUES(%s,%s,%s,%s)',(review['id'],self.settings.workspace_id,dataset_id,Jsonb(review)))
                    if kind=='study': labels[value['id']]=data['label']
                    elif kind=='analysis': labels[value['id']]=data['label']
                    elif kind=='cohort': labels[value['id']]=data['canonical_name']
                    return value
                studies=[add('study',{'label':f'Illustrative study {i+1}','design':None,'identity_basis':'Synthetic fixture','potential_duplicate_ids':[]},i) for i in range(study_count)]
                links=[add('document_study',{'document_id':doc,'study_id':studies[min(i,len(studies)-1)]['id']},i) for i,doc in enumerate(docs)]
                analyses=[add('analysis',{'study_id':studies[min(i,len(studies)-1)]['id'],'label':f'Illustrative analysis {i+1}','phenotype_original':None,'phenotype_normalized_id':None,'mapping_status':'unmapped','gene_ids':[],'variant_ids':[],'method':None,'stage':None,'reported_sample':None,'effect':None},i) for i in range(analysis_count)]
                cohorts=[add('cohort',{'canonical_name':'Illustrative cohort','aliases':[],'resource_identifiers':[]},i) for i in range(cohort_count)]
                uses=[]
                for i,analysis in enumerate(analyses):
                    uses.append(add('cohort_use',{'analysis_id':analysis['id'],'cohort_id':cohorts[min(i,len(cohorts)-1)]['id'],'release':None,'subset_label':None,'recruitment_period':None,'ancestry_reported':None,'inclusion_criteria':None,'reported_sample':None,'missingness':['No participant overlap established.']},i))
                if slug=='documented-subset':
                    base={'left_cohort_use_id':uses[0]['id'],'right_cohort_use_id':uses[1]['id'],'overlap_n':None,'denominator_definition':None,'rationale':'Illustrative only.'}
                    add('overlap_assertion',{**base,'relation':'subset'})
                    add('overlap_assertion',{**base,'relation':'explicitly_disjoint'},proposed=True)
                if slug=='meta-analysis':
                    for member in analyses[1:]: add('meta_membership',{'parent_analysis_id':analyses[0]['id'],'member_analysis_id':member['id'],'rationale':'Synthetic membership.'})
                snap=self.store.snapshot(c,dataset_id)
                self._build_assessment(c,dataset_id,None,None,docs,snap,'illustrative',None)
                if slug=='historical-revision':
                    second=add('study',{'label':'Illustrative study 2','design':None,'identity_basis':'Synthetic correction','potential_duplicate_ids':[]},1)
                    add('document_study',{'document_id':docs[1],'study_id':second['id']},1,links[1])
                    add('analysis',{**analyses[1]['data'],'study_id':second['id']},1,analyses[1])
                    snap=self.store.snapshot(c,dataset_id)
                    self._build_assessment(c,dataset_id,None,None,docs,snap,'illustrative',None)
        return self.fixture_view(slug)

    def fixture_view(self, slug):
        with self.store.connect() as c:
            row=c.execute("SELECT * FROM registry_datasets WHERE workspace_id=%s AND kind='illustrative' AND slug=%s",(self.settings.workspace_id,slug)).fetchone()
            if not row: raise RetrievalError('NOT_FOUND')
            assessments=[r['payload'] for r in c.execute('SELECT payload FROM registry_assessments WHERE dataset_id=%s ORDER BY payload->>\'created_at\'',(row['id'],)).fetchall()]
            selected=self._get_assessment(c,assessments[-1]['id'])
            detail=self._snapshot_detail(c,selected['evidence_registry_snapshot_id'])
            return {'dataset':{'id':str(row['id']),'kind':row['kind'],'label':row['label']},'draft_id':None,'context_id':None,'snapshot_id':None,
                    'document_ids':selected['document_ids'],'registry_revision':row['revision'],'records':detail['records'],'assertions':detail['assertions'],'reviews':detail['reviews'],
                    'original_assessment':None,'selected_assessment':selected,
                    'assessments':[{'id':a['id'],'basis':a['basis'],'registry_revision':a['registry_revision'],'created_at':a['created_at']} for a in assessments],
                    'legacy_unassessed':False,'source_options':[],'warnings':['Illustrative fixture only; not research evidence.']}

    def draft_view(self, draft_id, assessment_id=None):
        draft, context, mappings = self._scope(draft_id)
        with self.store.connect() as c:
            dataset=c.execute("SELECT * FROM registry_datasets WHERE workspace_id=%s AND kind='research'",(self.settings.workspace_id,)).fetchone()
            if not dataset: raise RetrievalError('REGISTRY_UNAVAILABLE')
            pin=c.execute('SELECT * FROM registry_draft_pins WHERE draft_id=%s AND workspace_id=%s',(draft_id,self.settings.workspace_id)).fetchone()
            original=self._get_assessment(c,pin['assessment_id']) if pin else None
            selected=self._get_assessment(c,assessment_id) if assessment_id else original
            if selected and (selected['draft_id'] != str(draft_id) or selected['dataset_id'] != str(dataset['id'])): raise RetrievalError('NOT_FOUND')
            assessments=[r['payload'] for r in c.execute('SELECT payload FROM registry_assessments WHERE workspace_id=%s AND dataset_id=%s AND draft_id=%s ORDER BY payload->>\'created_at\' DESC LIMIT 21',(self.settings.workspace_id,dataset['id'],draft_id)).fetchall()]
            records=self.store.current(c,dataset['id'])
            assertion_rows=c.execute('SELECT payload FROM registry_assertions WHERE workspace_id=%s AND dataset_id=%s AND NOT EXISTS (SELECT 1 FROM source_removal_registry t WHERE t.kind=\'registry_assertions\' AND t.id=registry_assertions.id) ORDER BY payload->>\'created_at\' LIMIT 201',(self.settings.workspace_id,dataset['id'])).fetchall()
            if len(assertion_rows)>200: raise RetrievalError('REGISTRY_LIMIT_REACHED')
            assertions=[{k:v for k,v in r['payload'].items() if not k.startswith('_')} for r in assertion_rows]
            reviews=[r['payload'] for r in c.execute('SELECT payload FROM registry_reviews WHERE workspace_id=%s AND dataset_id=%s AND NOT EXISTS (SELECT 1 FROM source_removal_registry t WHERE t.kind=\'registry_reviews\' AND t.id=registry_reviews.id) ORDER BY payload->>\'created_at\' LIMIT 201',(self.settings.workspace_id,dataset['id'])).fetchall()]
            if len(reviews)>200: raise RetrievalError('REGISTRY_LIMIT_REACHED')
            options=[{'chunk_id':m['chunk_id'],'source_span_id':m['source_span_id'],'source_start':m['source_start'],'source_end':m['source_end'],
                      'text':m['span_text'][m['source_start']:m['source_end']],'document_id':m['document_id'],'title':m['title']} for m in mappings]
            return {'dataset':{'id':str(dataset['id']),'kind':'research','label':dataset['label']},'draft_id':str(draft_id),'context_id':context['id'],
                    'snapshot_id':context['snapshot_id'],'document_ids':sorted({m['document_id'] for m in mappings}),
                    'registry_revision':dataset['revision'],'records':records,'assertions':assertions,'reviews':reviews,
                    'original_assessment':original,'selected_assessment':selected,
                    'assessments':[{'id':a['id'],'basis':a['basis'],'registry_revision':a['registry_revision'],'created_at':a['created_at']} for a in assessments[:20]],
                    'legacy_unassessed':pin is None,'source_options':options,
                    'warnings':['Older assessments omitted; retrieve them by ID.'] if len(assessments)>20 else []}
