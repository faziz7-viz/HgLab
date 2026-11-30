from uuid import uuid4
import pytest
from pydantic import ValidationError
from app.registry.contracts import RecordInput, ReviewInput, AssertionInput


def test_record_contract_rejects_untrusted_status_and_unknown_fields():
    data = {'draft_id': str(uuid4()), 'record_id': None, 'expected_revision_id': None,
            'type': 'study', 'data': {'label': 'Study', 'design': None, 'identity_basis': None, 'potential_duplicate_ids': []},
            'source_assertion_ids': [], 'identity_ambiguity': False}
    assert RecordInput.model_validate(data).type == 'study'
    for key in ('status', 'dataset_id', 'reviewer_id'):
        with pytest.raises(ValidationError):
            RecordInput.model_validate({**data, key: 'fixture_curated'})
    with pytest.raises(ValidationError):
        RecordInput.model_validate({**data, 'data': {**data['data'], 'extra': 'forged'}})


def test_human_attestation_requires_explicit_acknowledgement_and_reason():
    data = {'draft_id': str(uuid4()), 'record_id': str(uuid4()), 'expected_revision_id': str(uuid4()),
            'decision': 'accept', 'method': 'human_attestation', 'human_attestation': False, 'reason': 'Review'}
    with pytest.raises(ValidationError): ReviewInput.model_validate(data)
    with pytest.raises(ValidationError): ReviewInput.model_validate({**data, 'human_attestation': True, 'reason': '  '})
    assert ReviewInput.model_validate({**data, 'human_attestation': True}).human_attestation
    with pytest.raises(ValidationError): ReviewInput.model_validate({**data, 'method': 'fixture_curated'})


def test_assertion_rejects_extra_canonical_metadata():
    data = {'draft_id': str(uuid4()), 'chunk_id': str(uuid4()), 'source_span_id': str(uuid4()),
            'quote': 'quoted text', 'statement': 'identity assertion'}
    assert AssertionInput.model_validate(data).quote == 'quoted text'
    with pytest.raises(ValidationError): AssertionInput.model_validate({**data, 'document_id': str(uuid4())})


def test_booleans_are_strict_and_overlap_count_is_nonnegative_integer():
    data = {'draft_id': str(uuid4()), 'record_id': str(uuid4()), 'expected_revision_id': str(uuid4()),
            'decision': 'accept', 'method': 'human_attestation', 'human_attestation': 'yes', 'reason': 'Review'}
    with pytest.raises(ValidationError): ReviewInput.model_validate(data)
    base={'draft_id':str(uuid4()),'record_id':None,'expected_revision_id':None,'type':'overlap_assertion',
          'data':{'left_cohort_use_id':str(uuid4()),'right_cohort_use_id':str(uuid4()),'relation':'known_overlap',
                  'rationale':None,'overlap_n':None,'denominator_definition':None},'source_assertion_ids':[],'identity_ambiguity':False}
    with pytest.raises(ValidationError): RecordInput.model_validate({**base,'identity_ambiguity':1})
    for invalid in (True, 0.5, -1):
        with pytest.raises(ValidationError): RecordInput.model_validate({**base,'data':{**base['data'],'overlap_n':invalid}})
    assert RecordInput.model_validate({**base,'data':{**base['data'],'overlap_n':4}}).data['overlap_n'] == 4
