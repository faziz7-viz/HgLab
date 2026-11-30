import pytest
from pydantic import ValidationError
from app.evidence.contracts import MissingText, DraftInput


def test_missing_text_requires_known_value():
    assert MissingText(status='known', value='adults').value == 'adults'
    for status, value in [('known', None), ('known', ''), ('not_reported', 'adults')]:
        with pytest.raises(ValidationError):
            MissingText(status=status, value=value)


def test_draft_input_is_closed_and_bounded():
    with pytest.raises(ValidationError):
        DraftInput(context_id='00000000-0000-4000-8000-000000000001', question='x', model='other')
    with pytest.raises(ValidationError):
        DraftInput(context_id='00000000-0000-4000-8000-000000000001', question='x'*2001)


def test_configuration_hash_pins_prompt_and_provider_schemas_and_price():
    from app.evidence.service import CONFIG, CONFIG_HASH
    from app.evidence.provider import INSTRUCTIONS
    from app.evidence.proposals import Extraction, Draft, Support
    from app.retrieval.service import digest
    assert CONFIG['prompt_hash']==digest(INSTRUCTIONS)
    assert CONFIG['schema_hash']==digest({'extract':Extraction.model_json_schema(),'draft':Draft.model_json_schema(),'support':Support.model_json_schema()})
    assert CONFIG['price_checked_at']=='2026-11-01'
    assert CONFIG_HASH==digest(CONFIG)


def test_provider_narrative_is_bounded_before_public_result():
    from app.evidence.proposals import Draft
    with pytest.raises(ValidationError):
        Draft.model_validate({'claims':[],'limitations':['x'*2001],'unanswered_questions':[],'conflicts':[]})


def test_conflict_indexes_are_bounded_before_result_is_mutated():
    from app.evidence.proposals import Draft
    with pytest.raises(ValidationError):
        Draft.model_validate({'claims':[],'limitations':[],'unanswered_questions':[],'conflicts':[{'claim_indexes':[0]*9,'summary':'conflict'}]})


def test_configuration_pins_checker_version():
    from app.evidence.service import CONFIG
    from app.evidence.verifier import CHECKER_VERSION
    assert CHECKER_VERSION=='m08-v4' and CONFIG['checker_version']==CHECKER_VERSION
