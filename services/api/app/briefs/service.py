"""Local immutable brief revisions with canonical source and export gates."""
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import wraps
from hashlib import sha256
import json
from uuid import UUID,uuid4

from psycopg.types.json import Jsonb
from pydantic import ValidationError
from app.graph.deadline import bounded_local_seconds,source_phase,check
from app.retrieval.filters import FilterSpec
from app.retrieval.providers import RetrievalError
from app.retrieval.service import digest
from app.workflows.service import ReviewError
from . import contracts as C
from .store import BriefStore
from .render import TITLES,POLICY_NOTICE,unverified_context,context_paragraphs,artifact
from app.evidence.policy import policy_notice


class BriefError(Exception):
    pass


def stamp():return datetime.now(timezone.utc).isoformat()
def iso(value):return value.astimezone(timezone.utc).isoformat()
def hashed(value):return sha256(value.encode()).hexdigest()

def browser_body_sha256(value):
    # Browser pending-v1 canonicalizes sorted object keys with raw UTF-8 strings.
    return hashed(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False))


def bounded(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        try:
            with bounded_local_seconds(15):return fn(*args,**kwargs)
        except TimeoutError:raise BriefError('OPERATION_TIMEOUT') from None
        except (ValidationError,ValueError,TypeError,KeyError,AttributeError) as error:
            if isinstance(error,BriefError):raise
            raise BriefError('INTEGRITY_FAILED') from None
    return wrapped


def identity(value,code='INVALID_REQUEST'):
    try:return UUID(str(C.canonical_id(value)))
    except (ValueError,TypeError,AttributeError):raise BriefError(code) from None


def input_value(model,value):
    try:return model.model_validate(value).model_dump(mode='json')
    except (ValidationError,ValueError,TypeError):raise BriefError('INVALID_REQUEST') from None


def source_dependencies(c,workspace,run):
    parent=run['scope']['parent'];members=parent['members']
    if len(members)>100:raise BriefError('INTEGRITY_FAILED')
    docs={identity(x['document_id']) for x in members}
    snapshot=c.execute('SELECT payload,dataset_id FROM registry_snapshots WHERE workspace_id=%s AND id=%s',(workspace,run['registry_snapshot_id'])).fetchone()
    if not snapshot or digest(snapshot['payload'])!=run['registry_hash']:raise BriefError('SOURCE_UNAVAILABLE')
    dataset=c.execute('SELECT kind FROM registry_datasets WHERE id=%s AND workspace_id=%s',(snapshot['dataset_id'],workspace)).fetchone()
    if not dataset or dataset['kind']!='research':raise BriefError('ILLUSTRATIVE_NOT_ALLOWED')
    revisions=snapshot['payload']['record_revision_ids']
    if len(revisions)>200:raise BriefError('INTEGRITY_FAILED')
    records=c.execute('SELECT payload FROM registry_record_revisions WHERE workspace_id=%s AND dataset_id=%s AND id=ANY(%s)',(workspace,snapshot['dataset_id'],[identity(x) for x in revisions])).fetchall()
    if len(records)!=len(revisions):raise BriefError('SOURCE_UNAVAILABLE')
    assertion_ids=sorted({identity(i) for record in records for i in record['payload']['source_assertion_ids']})
    assertions=c.execute('SELECT payload FROM registry_assertions WHERE workspace_id=%s AND dataset_id=%s AND id=ANY(%s)',(workspace,snapshot['dataset_id'],assertion_ids)).fetchall()
    if len(assertions)!=len(assertion_ids):raise BriefError('SOURCE_UNAVAILABLE')
    docs.update(identity(x['payload']['document_id']) for x in assertions)
    # Registry._scope validates each assertion's original evidence context,
    # including every frozen corpus member, even uncited/excluded documents.
    # Read this immutable dependency graph before locks; canonical helpers
    # revalidate its contents while every discovered document is share-locked.
    draft_ids=sorted({identity(x['payload']['_draft_id']) for x in assertions})
    if len(assertion_ids)>200 or len(draft_ids)>200:raise BriefError('BRIEF_LIMIT_REACHED')
    origins=c.execute('SELECT ed.id,hs.id AS snapshot_id,hs.frozen AS hybrid_frozen,ds.frozen AS dense_frozen FROM evidence_drafts ed '
                      'JOIN contexts cx ON cx.id=ed.context_id AND cx.workspace_id=ed.workspace_id '
                      'JOIN hybrid_searches sr ON sr.id=cx.search_id AND sr.workspace_id=cx.workspace_id '
                      'JOIN hybrid_snapshots hs ON hs.id=sr.snapshot_id AND hs.workspace_id=sr.workspace_id '
                      'JOIN dense_snapshots ds ON ds.id=hs.dense_snapshot_id AND ds.workspace_id=hs.workspace_id '
                      'WHERE ed.workspace_id=%s AND ed.id=ANY(%s)',(workspace,draft_ids)).fetchall()
    if len(origins)!=len(draft_ids):raise BriefError('SOURCE_UNAVAILABLE')
    for origin in origins:
        check()
        members=origin['dense_frozen']['members']
        if len(members)>100 or members!=origin['hybrid_frozen']['members']:raise BriefError('SOURCE_UNAVAILABLE')
        docs.update(identity(member['document_id']) for member in members)
        if len(docs)>300:raise BriefError('BRIEF_LIMIT_REACHED')
    if len(docs)>300:raise BriefError('BRIEF_LIMIT_REACHED')
    return sorted(docs),sorted({origin['snapshot_id'] for origin in origins})


class BriefService:
    def __init__(self,settings,*,reviews,evidence,registry,graph):
        self.settings=settings;self.reviews=reviews;self.evidence=evidence;self.registry=registry;self.graph=graph
        self.store=BriefStore(settings)

    def initialize(self):self.store.initialize()

    def _run(self,c,run_id):
        row=c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s',(self.settings.workspace_id,run_id)).fetchone()
        if not row:raise BriefError('NOT_FOUND')
        if row['status'] not in ('completed','degraded','insufficient'):raise BriefError('RUN_UNAVAILABLE')
        if row['source_revoked_at'] or row.get('metadata_stale_at'):raise BriefError('SOURCE_UNAVAILABLE')
        return row

    def _dependencies(self,c,run):
        docs,_=source_dependencies(c,self.settings.workspace_id,run)
        return docs

    def _lock_sources(self,c,ids):
        rows=c.execute('SELECT id,state FROM documents WHERE workspace_id=%s AND id=ANY(%s) ORDER BY id FOR SHARE',(self.settings.workspace_id,ids)).fetchall()
        if len(rows)!=len(ids) or any(x['state']=='removed' for x in rows):raise BriefError('SOURCE_UNAVAILABLE')

    def _basis(self,c,run,dependencies):
        """Called only after the entire source closure is share-locked."""
        try:
            current=self._run(c,run['id'])
            if digest(current['profile'])!=current['configuration_hash']:raise BriefError('INTEGRITY_FAILED')
            snapshot=self.reviews.hybrid.store.snapshot(current['corpus_snapshot_id'])
            parent,items,eligible=self.reviews.hybrid._resolved(snapshot,FilterSpec.model_validate(current['input']['filters']))
            scope=current['scope']
            if (parent['frozen']!=scope['parent'] or scope['hybrid_configuration_hash']!=snapshot['configuration_hash'] or eligible!=scope['eligible_chunk_ids'] or digest(eligible)!=scope['scope_hash']):raise BriefError('SOURCE_UNAVAILABLE')
            detail=self.registry._snapshot_detail(c,current['registry_snapshot_id'])
            if detail['snapshot']['id']!=str(current['registry_snapshot_id']) or detail['snapshot']['revision']!=current['registry_revision'] or digest(detail['snapshot'])!=current['registry_hash']:raise BriefError('SOURCE_UNAVAILABLE')
            canonical_dependencies=self._dependencies(c,current)
            if canonical_dependencies!=dependencies:raise BriefError('SOURCE_UNAVAILABLE')
            wire=self.reviews.evidence_view(current['id'],self.evidence,self.registry)
            if wire['availability'] not in ('available','empty'):raise BriefError('SOURCE_UNAVAILABLE')
            draft,assessment=wire['draft'],wire['assessment']
            if draft:
                if assessment['basis']!='original_draft':raise BriefError('ILLUSTRATIVE_NOT_ALLOWED')
                if assessment['evidence_registry_snapshot_id']!=str(current['registry_snapshot_id']) or assessment['registry_revision']!=current['registry_revision']:raise BriefError('SOURCE_UNAVAILABLE')
                overlap=self.reviews.overlap_view(current['id'],self.evidence,self.registry,self.graph)
                if any(w['code']=='SOURCE_VERIFICATION_UNAVAILABLE' for w in overlap['warnings']):raise BriefError('SOURCE_UNAVAILABLE')
            else:
                if current['status']!='insufficient':raise BriefError('RUN_UNAVAILABLE')
                overlap={'coverage':'not_assessable','status':'not_assessed','results':[],'warnings':[]}
            config=current['profile'];econfig=config['evidence']
            if draft and (draft['configuration_hash']!=digest(econfig) or any(cite['checker_version']!=econfig['checker_version'] for cite in draft['citations'])):
                raise BriefError('INTEGRITY_FAILED')
            chunk_configs=sorted({item['chunk']['config_hash'] for item in items})
            # _resolved may exclude all chunks; retain full corpus config identities.
            chunk_sets=[identity(member['chunk_set_id']) for member in parent['frozen']['members']]
            rows=c.execute('SELECT payload FROM chunk_sets WHERE workspace_id=%s AND id=ANY(%s)',(self.settings.workspace_id,chunk_sets)).fetchall()
            if len(rows)!=len(chunk_sets):raise BriefError('SOURCE_UNAVAILABLE')
            chunk_configs=sorted({row['payload']['config_hash'] for row in rows})
            base={'run_id':str(current['id']),'source_draft_id':draft['id'] if draft else None,'source_draft_revision':draft['revision'] if draft else None,
                  'corpus_snapshot_id':str(current['corpus_snapshot_id']),'evidence_registry_snapshot_id':str(current['registry_snapshot_id']),
                  'registry_revision':current['registry_revision'],'registry_hash':current['registry_hash'],'assessment_id':assessment['id'] if assessment else None,
                  'trace_id':str(current['trace_id']),'configuration':{'profile_id':config['id'],'configuration_hash':current['configuration_hash'],
                  'evidence_configuration_hash':draft['configuration_hash'] if draft else digest(econfig),'model':econfig['model'],
                  'prompt_hash':econfig['prompt_hash'],'schema_hash':econfig['schema_hash'],'evidence_checker_version':econfig['checker_version'],
                  'retrieval_configuration_hash':snapshot['configuration_hash'],'context_configuration_hash':digest(config['context']),
                  'embedding_model':config['embedding']['model'],'embedding_dimensions':config['embedding']['dimensions'],'chunk_configuration_hashes':chunk_configs},
                  'original_claim_revisions':[],'original_citation_ids':[],'original_evidence_ids':[],
                  'original_count_summary_ids':[s['id'] for s in assessment['summaries']] if assessment else [],
                  'graph_result_ids':[r['id'] for r in overlap['results']],'source_dependency_count':len(dependencies),'verification_policy_version':C.POLICY_VERSION}
            C.Provenance.model_validate(base)
            # Current telemetry/head revision is deliberately outside immutable scientific basis.
            external=wire.get('external_context')
            if config['include_open_targets'] and not external:raise BriefError('SOURCE_UNAVAILABLE')
            basis_hash=digest({**({'external_context_sha256':external['payload_sha256']} if external else {}),'run_id':str(current['id']),'input':current['input'],'profile':config,'scope':scope,
                               'registry_hash':current['registry_hash'],'draft':draft,'assessment':assessment,
                               'graph':{'status':overlap['status'],'coverage':overlap['coverage'],'ids':base['graph_result_ids']}})
            return {'run':current,'wire':wire,'draft':draft,'assessment':assessment,'overlap':overlap,'provenance':base,
                    'basis_hash':basis_hash,'corpus_date':snapshot['frozen']['created_at'],'dependencies':dependencies}
        except BriefError:raise
        except (RetrievalError,ReviewError,ValueError,TypeError,KeyError,ValidationError):raise BriefError('SOURCE_UNAVAILABLE') from None

    def _brief(self,c,brief_id,lock=False):
        row=c.execute('SELECT * FROM briefs WHERE workspace_id=%s AND id=%s'+(' FOR UPDATE' if lock else ''),(self.settings.workspace_id,brief_id)).fetchone()
        if not row:raise BriefError('NOT_FOUND')
        return row

    def _revision(self,c,brief,revision_id=None):
        rid=revision_id or brief['current_revision_id']
        row=c.execute('SELECT * FROM brief_revisions WHERE workspace_id=%s AND brief_id=%s AND id=%s',(self.settings.workspace_id,brief['id'],rid)).fetchone()
        if not row:raise BriefError('NOT_FOUND')
        if row['basis_hash']!=brief['basis_hash']:raise BriefError('INTEGRITY_FAILED')
        return row

    @contextmanager
    def _protected(self,c,brief_id,*,current=None):
        initial=self._brief(c,brief_id)
        if initial['source_revoked_at']:raise BriefError('SOURCE_UNAVAILABLE')
        run=self._run(c,initial['run_id'])
        dependencies=self._dependencies(c,run)
        persisted=sorted(row['document_id'] for row in c.execute('SELECT document_id FROM brief_source_dependencies WHERE workspace_id=%s AND brief_id=%s',(self.settings.workspace_id,brief_id)).fetchall())
        if persisted!=dependencies:raise BriefError('SOURCE_UNAVAILABLE')
        self._lock_sources(c,dependencies)
        brief=self._brief(c,brief_id,lock=True)
        if brief['source_revoked_at']:raise BriefError('SOURCE_UNAVAILABLE')
        if current is not None and str(brief['current_revision_id'])!=str(current):raise BriefError('REVISION_CONFLICT')
        with source_phase():
            basis=self._basis(c,run,dependencies)
            if basis['basis_hash']!=brief['basis_hash']:raise BriefError('SOURCE_UNAVAILABLE')
            yield brief,basis

    def _selection(self,basis,content):
        draft=basis['draft'];by_id={x['id']:x for x in draft['claims']} if draft else {}
        if any(x['claim_id'] not in by_id for x in content['claims']):raise BriefError('INVALID_REQUEST')
        selected=[by_id[x['claim_id']] for x in content['claims']]
        provenance={**basis['provenance'],'original_claim_revisions':[{'claim_id':x['id'],'revision':x['revision']} for x in selected],
                    'original_citation_ids':sorted({i for x in selected for i in x['citation_ids']}),
                    'original_evidence_ids':sorted({i for x in selected for i in x['evidence_ids']})}
        return C.Provenance.model_validate(provenance).model_dump(mode='json')

    def _insert_revision(self,c,brief,basis,content,revision,parent):
        provenance=self._selection(basis,content);rid=uuid4()
        content_hash=digest({'content':content,'basis_hash':basis['basis_hash'],'provenance':provenance})
        row=c.execute('INSERT INTO brief_revisions(id,workspace_id,brief_id,revision,parent_revision_id,content_hash,basis_hash,provenance) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',
                      (rid,self.settings.workspace_id,brief['id'],revision,parent,content_hash,basis['basis_hash'],Jsonb(provenance))).fetchone()
        c.execute('INSERT INTO brief_revision_content(revision_id,workspace_id,brief_id,payload) VALUES(%s,%s,%s,%s)',(rid,self.settings.workspace_id,brief['id'],Jsonb(content)))
        c.execute('UPDATE briefs SET current_revision_id=%s WHERE workspace_id=%s AND id=%s',(rid,self.settings.workspace_id,brief['id']))
        return row

    def _content(self,c,revision):
        row=c.execute('SELECT payload FROM brief_revision_content WHERE workspace_id=%s AND revision_id=%s AND brief_id=%s',(self.settings.workspace_id,revision['id'],revision['brief_id'])).fetchone()
        if not row:raise BriefError('SOURCE_UNAVAILABLE')
        content=C.Content.model_validate(row['payload']).model_dump(mode='json')
        if digest({'content':content,'basis_hash':revision['basis_hash'],'provenance':revision['provenance']})!=revision['content_hash']:raise BriefError('INTEGRITY_FAILED')
        return content

    def _issues(self,basis,content):
        issues=[];original={x['id']:x for x in basis['draft']['claims']} if basis['draft'] else {}
        if not content['claims']:issues.append({'code':'NO_SUPPORTED_CLAIMS','claim_id':None})
        for claim in content['claims']:
            source=original.get(claim['claim_id'])
            if not source:raise BriefError('INVALID_REQUEST')
            if claim['text']!=source['claim_text']:issues.append({'code':'CLAIM_TEXT_CHANGED','claim_id':claim['claim_id']})
            elif source['verification_status']!='supported':issues.append({'code':'CLAIM_NOT_SUPPORTED','claim_id':claim['claim_id']})
        if content['notes'].strip():issues.append({'code':'UNVERIFIED_NOTES','claim_id':None})
        if unverified_context(basis['draft']):issues.append({'code':'UNVERIFIED_RUN_CONTEXT','claim_id':None})
        if basis['assessment']:
            from app.registry.counting import validate_count
            for summary in basis['assessment']['summaries']:
                if summary['statement'] is not None and not validate_count(basis['assessment'],summary['statement'],[summary['id']])['valid']:
                    issues.append({'code':'COUNT_VERIFICATION_FAILED','claim_id':None});break
        return issues

    def _records(self,c,revision,verification_id=None,review_id=None):
        query='SELECT payload FROM brief_verifications WHERE workspace_id=%s AND brief_id=%s AND revision_id=%s'
        params=[self.settings.workspace_id,revision['brief_id'],revision['id']]
        if verification_id is not None:query+=' AND id=%s';params.append(verification_id)
        value=c.execute(query+' ORDER BY created_at DESC,id DESC LIMIT 1',params).fetchone()
        if verification_id is not None and not value:raise BriefError('INTEGRITY_FAILED')
        verification=C.Verification.model_validate(value['payload']).model_dump(mode='json') if value else None
        review=None
        if verification:
            if verification['revision_id']!=str(revision['id']) or verification['content_hash']!=revision['content_hash'] or verification['basis_hash']!=revision['basis_hash']:raise BriefError('INTEGRITY_FAILED')
            query='SELECT payload FROM brief_reviews WHERE workspace_id=%s AND brief_id=%s AND revision_id=%s AND verification_id=%s'
            params=[self.settings.workspace_id,revision['brief_id'],revision['id'],verification['id']]
            if review_id is not None:query+=' AND id=%s';params.append(review_id)
            value=c.execute(query+' ORDER BY created_at DESC,id DESC LIMIT 1',params).fetchone()
            if review_id is not None and not value:raise BriefError('INTEGRITY_FAILED')
            review=C.HumanReview.model_validate(value['payload']).model_dump(mode='json') if value else None
            if review and (review['revision_id']!=str(revision['id']) or review['verification_id']!=verification['id']):raise BriefError('INTEGRITY_FAILED')
        status='reviewed' if review and verification['status']=='passed' else 'verified' if verification and verification['status']=='passed' else 'draft'
        return verification,review,status

    def _history(self,c,brief):
        rows=c.execute('SELECT * FROM brief_revisions WHERE workspace_id=%s AND brief_id=%s ORDER BY revision',(self.settings.workspace_id,brief['id'])).fetchall()
        if not 1<=len(rows)<=100 or [x['revision'] for x in rows]!=list(range(1,len(rows)+1)):raise BriefError('INTEGRITY_FAILED')
        return [{'id':str(row['id']),'revision':row['revision'],'parent_revision_id':str(row['parent_revision_id']) if row['parent_revision_id'] else None,
                 'created_at':iso(row['created_at']),'content_hash':row['content_hash'],'recorded_status':self._records(c,row)[2]} for row in rows]

    def _warnings(self,content,basis,unavailable=False):
        pairs=[('MACHINE_VERIFICATION_ONLY','Machine verification is not scientific truth or expert review.'),
               ('NEW_WORDING_REQUIRES_SOURCE_REVIEW',POLICY_NOTICE),
               ('ORIGINAL_COUNT_SCOPE','Count summaries retain their original included-context scope; cited-document counts describe this selected brief.'),
               ('OVERLAP_UNKNOWN','Independent studies and unique participants remain unassessed. Participant sizes must not be added.'),
               ('UNCLASSIFIED_EVIDENCE','Source statements are not separately classified as human genetic or functional evidence. Therapeutic interpretation is not established.'),
               ('DOWNLOADED_COPIES_NOT_RECALLABLE','Source withdrawal blocks later downloads; copies already downloaded outside the app cannot be recalled.')]
        if unavailable:pairs.append(('SOURCE_UNAVAILABLE','Source provenance is unavailable. Stored scientific content and downloads cannot be published.'))
        if content and content['notes'].strip():pairs.append(('UNVERIFIED_NOTES','User notes are unverified and block verified export.'))
        if basis and basis['run']['answer_status'] in ('partial','insufficient'):pairs.append(('PARTIAL_SOURCE_ANSWER','The original run did not provide a fully supported answer.'))
        if content is not None and not content['claims']:pairs.append(('NO_SUPPORTED_CLAIMS','No supported claim is selected. This can only be exported as a draft.'))
        return [{'code':code,'message':message} for code,message in pairs]

    def _presentation(self,c,basis,content,provenance,issues):
        draft=basis['draft'];original={x['id']:x for x in draft['claims']} if draft else {}
        citations=[x for x in (draft['citations'] if draft else []) if x['id'] in provenance['original_citation_ids']]
        refs=sorted({(x['document_id'],x['version_id'],x['metadata_revision_id']) for x in citations});refnum={key:i+1 for i,key in enumerate(refs)}
        references=[];source_citations=[]
        for key in refs:
            matching=[x for x in citations if (x['document_id'],x['version_id'],x['metadata_revision_id'])==key];first=matching[0]
            references.append({'number':refnum[key],**{k:first[k] for k in ('document_id','version_id','metadata_revision_id','title','doi','canonical_url','coverage')},'citation_ids':sorted(x['id'] for x in matching)})
        for cite in citations:
            row=c.execute('SELECT ch.payload AS chunk,sp.payload AS span,dv.content_hash FROM chunks ch JOIN source_spans sp ON sp.workspace_id=ch.workspace_id AND sp.id=%s AND sp.document_version_id=ch.document_version_id JOIN document_versions dv ON dv.id=sp.document_version_id AND dv.workspace_id=ch.workspace_id WHERE ch.workspace_id=%s AND ch.id=%s AND ch.document_id=%s AND ch.document_version_id=%s',
                          (cite['source_span_id'],self.settings.workspace_id,cite['chunk_id'],cite['document_id'],cite['version_id'])).fetchone()
            if not row or hashed(row['chunk']['text'])!=row['chunk']['text_hash'] or row['span']['raw_text'][cite['source_start']:cite['source_end']]!=cite['quote']:raise BriefError('SOURCE_UNAVAILABLE')
            source_citations.append({**cite,'reference_number':refnum[(cite['document_id'],cite['version_id'],cite['metadata_revision_id'])],
                                     'chunk_text_hash':row['chunk']['text_hash'],'source_span_text_hash':hashed(row['span']['raw_text']),'document_version_content_hash':row['content_hash']})
        concise=[];supporting=[];unresolved=[]
        issue_ids={x['claim_id'] for x in issues if x['claim_id']}
        for item in content['claims']:
            claim=original[item['claim_id']];numbers=sorted({x['reference_number'] for x in source_citations if x['id'] in claim['citation_ids']})
            label=' [unresolved edited or unsupported claim]' if item['claim_id'] in issue_ids else ''
            concise.append(item['text']+' '+''.join('['+str(n)+']' for n in numbers)+label)
            for cite in source_citations:
                if cite['id'] in claim['citation_ids']:supporting.append('['+str(cite['reference_number'])+'] Exact cited passage: '+cite['quote'])
        if not concise:concise=['No supported answer is selected. Evidence is insufficient for a verified brief.']
        context_notes=unverified_context(draft)
        limiting=[policy_notice(provenance['configuration']['evidence_checker_version']),'Original source statements are not separately classified. Functional evidence is unassessed; therapeutic interpretation is not established.']
        try:limiting.extend(context_paragraphs(context_notes))
        except ValueError:raise BriefError('BRIEF_LIMIT_REACHED') from None
        unresolved.extend(x['code']+((' · claim '+x['claim_id']) if x['claim_id'] else '') for x in issues)
        if content['notes'].strip():unresolved.append('Unverified user notes: '+content['notes'])
        if not unresolved:unresolved=['No included claim has a known failing machine check. Scientific completeness, broader applicability and expert review remain unresolved.']
        counts=basis['assessment']['summaries'] if basis['assessment'] else []
        count_text=['Original context counts are not selected-brief study counts. Independent studies and unique participants are unassessed; participant sizes must not be added.']
        count_text.extend(s['statement'] if s['statement'] is not None else s['unit'].replace('_',' ')+': unknown. '+s['reason'] for s in counts)
        overlap=basis['overlap'];count_text.append('Saved overlap coverage: '+overlap['coverage']+'; status: '+overlap['status']+'. A graph relationship does not establish independent replication.')
        ref_text=[]
        for ref in references:
            ref_text.append('['+str(ref['number'])+'] '+(ref['title'] or 'Title not reported')+' · document '+ref['document_id']+' · version '+ref['version_id']+' · metadata '+ref['metadata_revision_id']+' · '+ref['coverage']+((' · DOI '+ref['doi']) if ref['doi'] else '')+((' · Source URL '+ref['canonical_url']) if ref['canonical_url'] else ''))
        paragraphs=[['Question: '+basis['run']['input']['question'],'Scope filters: '+json.dumps(basis['run']['input']['filters'],sort_keys=True,ensure_ascii=False),'Corpus snapshot '+str(basis['run']['corpus_snapshot_id'])+' · recorded '+basis['corpus_date']],concise,supporting or ['No cited supporting passage is selected.'],limiting,count_text,unresolved,ref_text or ['No references are selected.'],
                    [POLICY_NOTICE,'Run '+str(basis['run']['id'])+' · trace '+str(basis['run']['trace_id']),'Profile '+provenance['configuration']['profile_id']+' · configuration '+provenance['configuration']['configuration_hash'],'Local reproducible artifact; no external enrichment. Machine verification is separate from local human attestation.']]
        external=basis['wire'].get('external_context')
        if external:
            from app.external_context.service import presentation
            paragraphs[-1][-1:] = presentation(external)
        return {'question':basis['run']['input']['question'],'filters':basis['run']['input']['filters'],'corpus_date':basis['corpus_date'],
                'selected_evidence_count':len(provenance['original_evidence_ids']),'cited_document_count':len({x['document_id'] for x in references}),
                'sections':[{'id':identity,'title':title,'paragraphs':values} for identity,title,values in zip(C.SECTION_IDS,TITLES,paragraphs)],
                'references':references,'citations':source_citations,'count_summaries':counts,
                'graph':{'status':overlap['status'],'coverage':overlap['coverage'],'result_ids':provenance['graph_result_ids'],
                         'warning_codes':[w['code'] for w in overlap['warnings']],'independent_studies':None,'unique_participants':None,'safe_to_sum':False}}

    def _view(self,c,brief,revision,basis=None,*,verification_id=None,review_id=None):
        verification,review,status=self._records(c,revision,verification_id,review_id);available=basis is not None
        content=self._content(c,revision) if available else None
        if available and self._selection(basis,content)!=revision['provenance']:raise BriefError('INTEGRITY_FAILED')
        issues=self._issues(basis,content) if available else [{'code':'SOURCE_UNAVAILABLE','claim_id':None}]
        if issues:status='draft'
        view={'external_context':basis['wire'].get('external_context') if available else None,'schema_version':'m12-brief-v1','id':str(brief['id']),'run_id':str(brief['run_id']),'revision_id':str(revision['id']),
              'revision':revision['revision'],'current_revision_id':str(brief['current_revision_id']),'is_current':revision['id']==brief['current_revision_id'],
              'created_at':iso(revision['created_at']),'content_hash':revision['content_hash'],'basis_hash':revision['basis_hash'],
              'availability':'available' if available else 'source_unavailable','unavailable_reason':None if available else 'SOURCE_UNAVAILABLE','status':status,
              'content':content,'available_claims':[{'claim_id':x['id'],'revision':x['revision'],'text':x['claim_text'],'verification_status':x['verification_status']} for x in basis['draft']['claims']] if available and basis['draft'] else [] if available else None,
              'verification':verification,'review':review,'presentation':self._presentation(c,basis,content,revision['provenance'],issues) if available else None,
              'provenance':revision['provenance'],'issues':issues,'warnings':self._warnings(content,basis,not available),'history':self._history(c,brief)}
        return C.BriefView.model_validate(view).model_dump(mode='json')

    def _operation_key(self,c,key,operation,target,body):
        key=identity(key);request_hash=digest({'operation':operation,'target':str(target) if target else None,'body':body})
        c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:brief-key:{key}',))
        if c.execute('SELECT 1 FROM brief_retired_operation_keys WHERE workspace_id=%s AND key=%s',(self.settings.workspace_id,key)).fetchone():raise BriefError('OPERATION_RETIRED')
        row=c.execute('SELECT * FROM brief_operation_keys WHERE workspace_id=%s AND key=%s',(self.settings.workspace_id,key)).fetchone()
        if row and (row['request_hash']!=request_hash or row['operation']!=operation):raise BriefError('IDEMPOTENCY_CONFLICT')
        return key,request_hash,row,browser_body_sha256(body)

    def _bind(self,c,key,request_hash,operation,brief,revision,export=None,*,body_sha256,verification_id=None,review_id=None):
        c.execute('INSERT INTO brief_operation_keys(workspace_id,key,operation,request_hash,brief_id,revision_id,export_id,verification_id,review_id,body_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(self.settings.workspace_id,key,operation,request_hash,brief,revision,export,verification_id,review_id,body_sha256))

    def _size(self,value):
        if len(json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode())>C.MAX_WIRE_BYTES:raise BriefError('BRIEF_LIMIT_REACHED')
        return value

    @bounded
    def create(self,value,key):
        body=input_value(C.CreateInput,value)
        with self.store.connect() as c:
            key,request_hash,prior,body_sha=self._operation_key(c,key,'create',None,body)
            if prior:return {'brief':self._get(c,prior['brief_id'],prior['revision_id']),'reused':True}
            run=self._run(c,body['run_id']);deps=self._dependencies(c,run);self._lock_sources(c,deps)
            with source_phase():
                basis=self._basis(c,run,deps)
                content={'claims':body['claims'],'notes':body['notes']}
                if (run['answer_status'] in ('partial','insufficient') or not body['claims']) and not body['acknowledge_partial']:raise BriefError('PARTIAL_ACK_REQUIRED')
                self._selection(basis,content)
                bid=uuid4();brief=c.execute('INSERT INTO briefs(id,workspace_id,run_id,basis_hash) VALUES(%s,%s,%s,%s) RETURNING *',(bid,self.settings.workspace_id,run['id'],basis['basis_hash'])).fetchone()
                for doc in deps:c.execute('INSERT INTO brief_source_dependencies(workspace_id,brief_id,document_id) VALUES(%s,%s,%s)',(self.settings.workspace_id,bid,doc))
                revision=self._insert_revision(c,brief,basis,content,1,None);brief['current_revision_id']=revision['id']
                self._bind(c,key,request_hash,'create',bid,revision['id'],body_sha256=body_sha)
                result={'brief':self._view(c,brief,revision,basis),'reused':False};return self._size(result)

    def _get(self,c,brief_id,revision_id=None,*,verification_id=None,review_id=None):
        try:
            with self._protected(c,brief_id) as (brief,basis):
                revision=self._revision(c,brief,revision_id)
                return self._view(c,brief,revision,basis,verification_id=verification_id,review_id=review_id)
        except BriefError as error:
            if str(error) not in ('SOURCE_UNAVAILABLE','ILLUSTRATIVE_NOT_ALLOWED'):raise
            brief=self._brief(c,brief_id,lock=True);revision=self._revision(c,brief,revision_id)
            return self._view(c,brief,revision,None,verification_id=verification_id,review_id=review_id)

    @bounded
    def get(self,brief_id,revision_id=None):
        brief_id=identity(brief_id,'NOT_FOUND');revision_id=identity(revision_id,'NOT_FOUND') if revision_id else None
        with self.store.connect() as c:return self._size(self._get(c,brief_id,revision_id))

    @bounded
    def edit(self,brief_id,value,key):
        bid=identity(brief_id,'NOT_FOUND');body=input_value(C.EditInput,value)
        with self.store.connect() as c:
            key,h,prior,body_sha=self._operation_key(c,key,'edit',bid,body)
            if prior:return {'brief':self._get(c,prior['brief_id'],prior['revision_id']),'reused':True}
            with self._protected(c,bid,current=body['expected_revision_id']) as (brief,basis):
                old=self._revision(c,brief)
                if old['revision']>=100:raise BriefError('BRIEF_LIMIT_REACHED')
                revision=self._insert_revision(c,brief,basis,{'claims':body['claims'],'notes':body['notes']},old['revision']+1,old['id'])
                brief['current_revision_id']=revision['id'];self._bind(c,key,h,'edit',bid,revision['id'],body_sha256=body_sha)
                return self._size({'brief':self._view(c,brief,revision,basis),'reused':False})

    @bounded
    def verify(self,brief_id,value,key):
        bid=identity(brief_id,'NOT_FOUND');body=input_value(C.VerifyInput,value)
        with self.store.connect() as c:
            key,h,prior,body_sha=self._operation_key(c,key,'verify',bid,body)
            if prior:return {'brief':self._get(c,prior['brief_id'],prior['revision_id'],verification_id=prior['verification_id'],review_id=prior['review_id']),'reused':True}
            with self._protected(c,bid,current=body['expected_revision_id']) as (brief,basis):
                revision=self._revision(c,brief);content=self._content(c,revision);issues=self._issues(basis,content)
                if c.execute('SELECT count(*) AS n FROM brief_verifications WHERE workspace_id=%s AND brief_id=%s',(self.settings.workspace_id,bid)).fetchone()['n']>=100:raise BriefError('BRIEF_LIMIT_REACHED')
                result={'id':str(uuid4()),'revision_id':str(revision['id']),'content_hash':revision['content_hash'],'basis_hash':revision['basis_hash'],
                        'checker_version':C.POLICY_VERSION,'checked_at':stamp(),'status':'failed' if issues else 'passed','issues':issues}
                C.Verification.model_validate(result)
                c.execute('INSERT INTO brief_verifications(id,workspace_id,brief_id,revision_id,payload) VALUES(%s,%s,%s,%s,%s)',(result['id'],self.settings.workspace_id,bid,revision['id'],Jsonb(result)))
                self._bind(c,key,h,'verify',bid,revision['id'],body_sha256=body_sha,verification_id=result['id'])
                return self._size({'brief':self._view(c,brief,revision,basis),'reused':False})

    @bounded
    def review(self,brief_id,value,key):
        bid=identity(brief_id,'NOT_FOUND');body=input_value(C.ReviewInput,value)
        with self.store.connect() as c:
            key,h,prior,body_sha=self._operation_key(c,key,'review',bid,body)
            if prior:return {'brief':self._get(c,prior['brief_id'],prior['revision_id'],verification_id=prior['verification_id'],review_id=prior['review_id']),'reused':True}
            with self._protected(c,bid,current=body['expected_revision_id']) as (brief,basis):
                revision=self._revision(c,brief);view=self._view(c,brief,revision,basis)
                if view['status'] not in ('verified','reviewed') or not view['verification'] or view['verification']['id']!=body['verification_id']:raise BriefError('REVIEW_NOT_ALLOWED')
                if c.execute('SELECT count(*) AS n FROM brief_reviews WHERE workspace_id=%s AND brief_id=%s',(self.settings.workspace_id,bid)).fetchone()['n']>=100:raise BriefError('BRIEF_LIMIT_REACHED')
                record={'id':str(uuid4()),'revision_id':str(revision['id']),'verification_id':body['verification_id'],'method':'human_attestation','reviewer_id':'local-human-attested','created_at':stamp(),'reason_hash':hashed(body['reason'])}
                C.HumanReview.model_validate(record)
                c.execute('INSERT INTO brief_reviews(id,workspace_id,brief_id,revision_id,verification_id,payload) VALUES(%s,%s,%s,%s,%s,%s)',(record['id'],self.settings.workspace_id,bid,revision['id'],body['verification_id'],Jsonb(record)))
                c.execute('INSERT INTO brief_review_content(review_id,workspace_id,brief_id,reason) VALUES(%s,%s,%s,%s)',(record['id'],self.settings.workspace_id,bid,body['reason']))
                self._bind(c,key,h,'review',bid,revision['id'],body_sha256=body_sha,verification_id=body['verification_id'],review_id=record['id'])
                return self._size({'brief':self._view(c,brief,revision,basis),'reused':False})

    @bounded
    def export(self,brief_id,value,key):
        bid=identity(brief_id,'NOT_FOUND');body=input_value(C.ExportInput,value)
        with self.store.connect() as c:
            key,h,prior,body_sha=self._operation_key(c,key,'export',bid,body)
            if prior:return {'export':self._get_export(c,prior['export_id']),'reused':True}
            with self._protected(c,bid,current=body['expected_revision_id']) as (brief,basis):
                revision=self._revision(c,brief);view=self._view(c,brief,revision,basis)
                if body['mode']=='verified' and view['status'] not in ('verified','reviewed'):raise BriefError('VERIFICATION_REQUIRED')
                if c.execute('SELECT count(*) AS n FROM brief_exports WHERE workspace_id=%s AND brief_id=%s',(self.settings.workspace_id,bid)).fetchone()['n']>=100:raise BriefError('BRIEF_LIMIT_REACHED')
                eid=str(uuid4());created=stamp();format=body['format'];text,md_hash,manifest_hash=artifact(view,eid,created,format,body['mode'])
                metadata={'schema_version':'m12-export-v1','id':eid,'brief_id':str(bid),'revision_id':str(revision['id']),'revision':revision['revision'],'run_id':str(brief['run_id']),
                          'created_at':created,'format':format,'mode':body['mode'],'filename':f'brief-{bid}-r{revision["revision"]}-{eid}.'+('md' if format=='markdown' else 'json'),
                          'media_type':'text/markdown; charset=utf-8' if format=='markdown' else 'application/json; charset=utf-8',
                          'content_sha256':hashed(text),'markdown_sha256':md_hash,'manifest_sha256':manifest_hash,'content_bytes':len(text.encode())}
                result=C.ExportView.model_validate({**metadata,'content':text,'availability':'available','unavailable_reason':None}).model_dump(mode='json');self._size({'export':result,'reused':False})
                c.execute('INSERT INTO brief_exports(id,workspace_id,brief_id,revision_id,metadata) VALUES(%s,%s,%s,%s,%s)',(eid,self.settings.workspace_id,bid,revision['id'],Jsonb(metadata)))
                c.execute('INSERT INTO brief_export_content(export_id,workspace_id,brief_id,content) VALUES(%s,%s,%s,%s)',(eid,self.settings.workspace_id,bid,text))
                self._bind(c,key,h,'export',bid,revision['id'],eid,body_sha256=body_sha)
                return {'export':result,'reused':False}

    def _get_export(self,c,export_id):
        row=c.execute('SELECT * FROM brief_exports WHERE workspace_id=%s AND id=%s',(self.settings.workspace_id,export_id)).fetchone()
        if not row:raise BriefError('NOT_FOUND')
        metadata=row['metadata']
        if metadata['id']!=str(row['id']) or metadata['brief_id']!=str(row['brief_id']) or metadata['revision_id']!=str(row['revision_id']):raise BriefError('INTEGRITY_FAILED')
        content=None;available=False
        try:
            with self._protected(c,row['brief_id']) as (brief,basis):
                revision=self._revision(c,brief,row['revision_id']);view=self._view(c,brief,revision,basis)
                if metadata['run_id']!=view['run_id'] or metadata['revision']!=view['revision']:raise BriefError('INTEGRITY_FAILED')
                if metadata['mode']=='verified' and (view['issues'] or view['status'] not in ('verified','reviewed')):raise BriefError('SOURCE_UNAVAILABLE')
                payload=c.execute('SELECT content FROM brief_export_content WHERE workspace_id=%s AND brief_id=%s AND export_id=%s',(self.settings.workspace_id,row['brief_id'],export_id)).fetchone()
                if not payload:raise BriefError('SOURCE_UNAVAILABLE')
                content=payload['content']
                if hashed(content)!=metadata['content_sha256'] or len(content.encode())!=metadata['content_bytes']:raise BriefError('INTEGRITY_FAILED')
                available=True
        except BriefError as error:
            if str(error) not in ('SOURCE_UNAVAILABLE','ILLUSTRATIVE_NOT_ALLOWED'):raise
        return C.ExportView.model_validate({**metadata,'content':content if available else None,'availability':'available' if available else 'source_unavailable','unavailable_reason':None if available else 'SOURCE_UNAVAILABLE'}).model_dump(mode='json')

    @bounded
    def get_export(self,export_id):
        with self.store.connect() as c:return self._size(self._get_export(c,identity(export_id,'NOT_FOUND')))


    @bounded
    def resolve_operation(self,key,value):
        """Atomically resolve an exact outcome or fence its original key forever.

        This deliberately reads only immutable identity metadata. It does not
        restore source prose, make a scientific write, or transfer an attestation.
        """
        key=identity(key);body=input_value(C.ResolveInput,value)
        with self.store.connect() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:brief-key:{key}',))
            row=c.execute('SELECT * FROM brief_operation_keys WHERE workspace_id=%s AND key=%s',(self.settings.workspace_id,key)).fetchone()
            retired=c.execute('SELECT binding FROM brief_retired_operation_keys WHERE workspace_id=%s AND key=%s',(self.settings.workspace_id,key)).fetchone()
            if row and retired:raise BriefError('INTEGRITY_FAILED')
            receipt=None
            if row:
                brief=self._brief(c,row['brief_id']);revision=self._revision(c,brief,row['revision_id'])
                expected=(str(revision['parent_revision_id']) if revision['parent_revision_id'] else None) if row['operation']=='edit' else None if row['operation']=='create' else str(row['revision_id'])
                binding={'action':row['operation'],'run_id':str(brief['run_id']),
                         'brief_id':None if row['operation']=='create' else str(brief['id']),
                         'expected_revision_id':expected,'body_sha256':row['body_sha256']}
                if binding!=body:raise BriefError('IDEMPOTENCY_CONFLICT')
                receipt={'brief_id':str(brief['id']),'revision_id':str(revision['id']),'revision':revision['revision'],
                         'parent_revision_id':str(revision['parent_revision_id']) if revision['parent_revision_id'] else None,
                         **{field:str(row[field]) if row[field] else None for field in ('verification_id','review_id','export_id')}}
                status='committed'
            elif retired:
                if retired['binding']!=body:raise BriefError('IDEMPOTENCY_CONFLICT')
                status='retired'
            else:
                # Reject foreign IDs even though no scientific availability is required.
                run=c.execute('SELECT id FROM review_runs WHERE workspace_id=%s AND id=%s',(self.settings.workspace_id,body['run_id'])).fetchone()
                if not run:raise BriefError('NOT_FOUND')
                if body['brief_id'] is not None:
                    brief=self._brief(c,body['brief_id'])
                    if str(brief['run_id'])!=body['run_id']:raise BriefError('IDEMPOTENCY_CONFLICT')
                    self._revision(c,brief,body['expected_revision_id'])
                c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:brief-retired-key-cap',))
                if c.execute('SELECT count(*) AS n FROM brief_retired_operation_keys WHERE workspace_id=%s',(self.settings.workspace_id,)).fetchone()['n']>=10000:raise BriefError('BRIEF_LIMIT_REACHED')
                c.execute('INSERT INTO brief_retired_operation_keys(workspace_id,key,binding) VALUES(%s,%s,%s)',(self.settings.workspace_id,key,Jsonb(body)))
                status='retired'
            return C.OperationResolution.model_validate({'schema_version':'m12-operation-resolution-v1','key':str(key),**body,'status':status,'receipt':receipt}).model_dump(mode='json')
