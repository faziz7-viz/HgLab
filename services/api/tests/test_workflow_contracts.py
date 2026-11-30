from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.workflows.contracts import RunInput, validate_state


def request():
    return {'question': 'What is known?', 'corpus_snapshot_id': str(uuid4()),
            'filters': {}, 'include_open_targets': False, 'profile_id': 'papers-m11-v1'}


def test_run_input_rejects_untrusted_configuration_and_enrichment():
    data = request()
    with pytest.raises(ValidationError):
        RunInput.model_validate({**data, 'workspace_id': str(uuid4())})
    with pytest.raises(ValidationError):
        RunInput.model_validate({**data, 'include_open_targets': True})
    with pytest.raises(ValidationError):
        RunInput.model_validate({**data, 'filters': {'year_min': True}})


def test_checkpoint_state_rejects_content_and_foreign_fields():
    valid = {'schema_version': 'm11-state-v1', 'run_id': str(uuid4()),
             'workspace_id': str(uuid4()), 'profile_id': 'papers-m11-v1',
             'configuration_hash': 'a' * 64, 'repair_count': 0}
    assert validate_state(valid) == valid
    with pytest.raises(ValueError):
        validate_state({**valid, 'question': 'private source text'})
    with pytest.raises(ValueError):
        validate_state({**valid, 'repair_count': True})


def test_snapshot_uuid_must_be_canonical():
    data = request()
    with pytest.raises(ValidationError):
        RunInput.model_validate({**data, 'corpus_snapshot_id': data['corpus_snapshot_id'].replace('-', '')})


def test_overlap_stage_reference_is_a_uuid_not_scientific_content():
    state={'schema_version':'m11-state-v1','run_id':str(uuid4()),'workspace_id':str(uuid4()),
           'profile_id':'papers-m11-v1','configuration_hash':'a'*64,'overlap_ref':str(uuid4())}
    assert validate_state(state)==state
    with pytest.raises(ValueError): validate_state({**state,'overlap_ref':'private source text'})


def test_usage_response_contract_rejects_unknown_and_hostile_numbers():
    from app.workflows.contracts import RunUsage
    valid={'generation_calls':0,'repair_count':0,'embedding_calls':0,'rerank_calls':0,'graph_queries':0,
           'new_estimated_usd':0.,'reused_estimated_usd':0.,'reserved_usd':.25,'uncertain_usd':0.,'cost_status':'partial','uncertain':False}
    assert RunUsage.model_validate(valid).generation_calls==0
    for update in ({'generation_calls':True},{'reserved_usd':float('nan')},{'unknown':'secret'},{'repair_count':2}):
        with pytest.raises(ValidationError):RunUsage.model_validate({**valid,**update})
