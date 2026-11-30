"""Deterministic eight-section projections. No generated review prose is trusted."""
from hashlib import sha256
import html
import json
import re
from .contracts import Manifest, ManifestCitation

TITLES=('Question and scope','Concise answer','Supporting evidence','Conflicting and limiting evidence',
        'Cohort overlap and counting limitations','Unresolved questions','References','Method and provenance')
FIXED_NOTICE='Machine support checks are not expert review. All claims require exact wording in every cited quotation; quantitative claims also require a safe source.'
POLICY_NOTICE='Verification reuses semantic support only for exact original claim wording and reruns deterministic source and count checks. New scientific wording requires a new source review.'


def unverified_context(draft):
    if not draft:return []
    values=[]
    for key in ('limitations','unanswered_questions'):
        values.extend(x for x in draft[key] if x and x!=FIXED_NOTICE)
    for conflict in draft['conflicts']:
        # Preserve structured conflict proposals as explicitly unverified data.
        values.append(json.dumps(conflict,sort_keys=True,ensure_ascii=False,separators=(',',':')))
    for item in draft['claims']+draft['evidence']:
        values.extend(x for x in item['limitations'] if x)
    return values


def context_paragraphs(values):
    """Keep every labeled item intact while respecting the shared section bounds."""
    paragraphs=[]
    for value in values:
        item='Unverified original run context: '+value
        if len(item)>12000:raise ValueError('context exceeds paragraph bound')
        if paragraphs and len(paragraphs[-1])+2+len(item)<=12000:
            paragraphs[-1]+='\n\n'+item
        else:paragraphs.append(item)
    if len(paragraphs)>38:raise ValueError('context exceeds section bound')
    return paragraphs


def markdown_escape(value):
    text=html.escape(str(value),quote=False)
    return re.sub(r'([\\`*_{}\[\]()#+.!|>~-])',r'\\\1',text)


def markdown(view, mode):
    """No per-export identity/time: separate formats share the same exact bytes."""
    status='DRAFT — NOT VERIFIED' if mode=='draft' else 'VERIFIED — MACHINE CHECKS PASSED' if view['status']!='reviewed' else 'VERIFIED — LOCAL HUMAN ATTESTATION RECORDED'
    result=['# Human Genetics Evidence Lab', '', '**'+status+'**', '',
            'Brief '+view['id']+' · revision '+str(view['revision'])+' · '+view['revision_id'],
            'Run '+view['run_id'], 'Content SHA256 '+view['content_hash'], '',
            'Machine checks do not establish scientific truth. A local human attestation is not authenticated expert certification.', '']
    for section in view['presentation']['sections']:
        result.extend(['## '+section['title'],''])
        for paragraph in section['paragraphs']:
            result.extend([markdown_escape(paragraph),''])
    result.extend(['## Export checks',''])
    if mode=='draft':result.extend(['DRAFT — NOT VERIFIED. Included issues and edited wording remain unresolved.',''])
    if view['verification']:
        result.extend(['Recorded verification '+view['verification']['id']+' · '+view['verification']['checked_at'],''])
    for issue in view['issues']:result.append('- '+issue['code']+((' · claim '+issue['claim_id']) if issue['claim_id'] else ''))
    result.extend(['', 'Already downloaded files are outside application control; source withdrawal blocks later app downloads.', ''])
    return '\n'.join(result)


def artifact(view, identity, created_at, format, mode):
    import copy
    projected=copy.deepcopy(view)
    if mode=='draft':projected['status']='draft';projected['review']=None
    md=markdown(projected,mode);md_hash=sha256(md.encode()).hexdigest()
    presentation=copy.deepcopy(projected['presentation'])
    fields=ManifestCitation.model_fields
    presentation['citations']=[{key:value for key,value in citation.items() if key in fields} for citation in presentation['citations']]
    manifest={'schema_version':'m12-evidence-manifest-v1','export':{'id':identity,'created_at':created_at,'format':format,'mode':mode},
              'brief':{key:projected[key] for key in ('id','revision_id','revision','created_at','content_hash','basis_hash','status')},
              'content':projected['content'],'presentation':presentation,'provenance':projected['provenance'],
              'verification':projected['verification'],'review':projected['review'],'issues':projected['issues'],'warnings':projected['warnings'],'markdown_sha256':md_hash}
    if projected.get('external_context'):
        manifest['external_context']=projected['external_context']
    checked=Manifest.model_validate(manifest).model_dump(mode='json',exclude={'external_context'} if 'external_context' not in manifest else set())
    raw=json.dumps(checked,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n'
    content=md if format=='markdown' else raw
    return content,md_hash,sha256(raw.encode()).hexdigest()
