"""Offline deterministic synthesis from validated receipts and frozen local identities."""
import re
from collections import defaultdict
from uuid import UUID,uuid5


from pydantic import ValidationError

from app.integrations.open_targets.contracts import MCPError, digest
from app.integrations.open_targets.service import ReplayClient, run_diagnostic
from app.retrieval.filters import FilterSpec, matches_metadata
from .contracts import CONTRACT_SHA256, ExternalContext, ExternalScope


def context_id(run_id):
    return str(uuid5(UUID(str(run_id)), "m15-external-context"))


class ReceiptPrefix(ReplayClient):
    """A missing exchange ends the local replay without making any network request."""
    exhausted = False

    def rpc(self, method, params=None, *, notification=False):
        if self.http_requests == len(self._saved) and self.terminal_rejection is None:
            self.exhausted = True
            raise MCPError('TRANSPORT_ERROR')
        return super().rpc(method, params, notification=notification)


def publication(identifier, index):
    link = dict(identifier=identifier,document_id=None,metadata_revision_id=None,study_ids=[])
    if identifier is None:
        return {**link,'status':'missing'}
    if not re.fullmatch(r'[0-9]{1,12}', identifier):
        return {**link,'status':'unsupported'}
    matches = index.get(identifier, [])
    if len(matches) != 1:
        return {**link,'status':'ambiguous' if matches else 'unmatched'}
    return {**link,'status':'matched',**{k:matches[0][k] for k in ('document_id','metadata_revision_id','study_ids')}}


def freeze(identity, workspace, run_id, scope, filters, receipts, *, members=(), interruption=None, rejection=None):
    value, _ = freeze_with_pagination(identity, workspace, run_id, scope, filters, receipts,
                                     members=members, interruption=interruption, rejection=rejection)
    return value


def freeze_with_pagination(identity, workspace, run_id, scope, filters, receipts, *, members=(),
                           interruption=None, rejection=None):
    """Return the public projection and the exact pagination outcome from local replay."""
    request = ExternalScope.model_validate(scope).model_dump()
    spec = FilterSpec.model_validate(filters)
    index = defaultdict(list)
    for member in members:
        if member['pmid']:
            index[member['pmid']].append(member)
    try:
        client = ReceiptPrefix(receipts, rejection)
        result = run_diagnostic(client, **request)
        client.assert_consumed()
        records = []
        for row in result['records']:
            metadata = {'target_ids':[row['target']['id']], 'phenotype_ids':[row['disease']['id']]}
            if matches_metadata(metadata, spec):
                records.append(dict(id=row['id'],datasource_id=row['datasourceId'],datatype_id=row['datatypeId'],
                    score=row['score'],target_id=row['target']['id'],phenotype_id=row['disease']['id'],
                    literature=row['literature'],provenance=row['provenance'],
                    publications=[publication(lit,index) for lit in row['literature'] or [None]]))
        def selected(entity):
            return {key:entity[key] for key in ('id','label','selection','provenance')} if entity else None
        page = result['pagination']
        label_release = result['provenance']['label_release_if_supplied']
        value = dict(schema_version='m15-external-v1',id=identity,workspace_id=workspace,run_id=run_id,
            source='Open Targets',request=request,contract_sha256=CONTRACT_SHA256,cost_status='unknown',
            target=selected(result['target']),phenotype=selected(result['phenotype']),candidates=result['candidates'],
            status=result['status'],complete=result['complete'],error_code=result['error_code'],
            retrieved_at=result['provenance']['retrieved_at'],release=result['release_if_supplied'] or label_release,
            release_provenance=result['release_provenance'] or result['provenance']['label_release_provenance'],
            raw_sha256=[r['raw_sha256'] for r in receipts],pages=page['pages'],reported_total=page['reported_total'],
            returned=page['returned'],excluded_by_filters=page['returned']-len(records),records=records)
        if interruption=='REPLAY_INVALID':
            value.update(error_code=interruption,complete=False,status='partial' if page['returned'] else 'unavailable')
        elif client.exhausted:
            value['error_code'] = interruption or 'ATTEMPT_INTERRUPTED'
        return ExternalContext.model_validate({**value,'payload_sha256':digest(value)}).model_dump(), page['reason']
    except (ValueError,KeyError,TypeError,MCPError,ValidationError):
        if not receipts and not rejection:
            raise
        # Rejection proof follows the receipts. Remove exactly the unproven suffix,
        # then replay the preceding immutable sequence from its first request.
        prefix=receipts if rejection else receipts[:-1]
        return freeze_with_pagination(identity,workspace,run_id,scope,filters,prefix,members=members,interruption='REPLAY_INVALID')


def presentation(value):
    """Literal source context for the Brief's method section and Markdown export."""
    result = ['Open Targets database context',
              f"Status {value['status']}. Returned {value['returned']} records. Excluded by filters {value['excluded_by_filters']}.",
              'Database records do not change the paper, study, cohort or participant counts. Effect direction is unknown.']
    if value['error_code']:
        result.append('External review status '+value['error_code']+'.')
    if value['retrieved_at']:
        result.append('Retrieved '+value['retrieved_at']+'.')
    for name in ('target','phenotype'):
        entity=value[name]
        if entity:
            result.append(f"Selected {name}: {entity['label']} ({entity['id']}).")
    for record in value['records']:
        matched=[f"{p['identifier']} (document {p['document_id']})" for p in record['publications'] if p['status']=='matched']
        text=f"Record {record['id']} · source {record['datasource_id']} · type {record['datatype_id']} · source-defined score {record['score']}."
        if matched:
            text += ' Matched PMID: '+', '.join(matched)+'.'
        citation=next(c for c in record['provenance'] if c['field']=='score')
        result.append(text+' Source field '+citation['pointer']+' · raw SHA-256 '+citation['raw_sha256']+'.')
    return result
