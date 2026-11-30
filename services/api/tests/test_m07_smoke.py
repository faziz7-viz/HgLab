"""Acceptance checker rejects invalid successful-looking context reports."""
import importlib.util
from pathlib import Path
import copy
import pytest

path = Path(__file__).resolve().parents[3] / 'scripts/m07_smoke.py'
spec = importlib.util.spec_from_file_location('m07_smoke', path)
module = importlib.util.module_from_spec(spec)


def checker():
    assert path.exists(), 'M07 acceptance checker is not implemented'
    spec.loader.exec_module(module)
    return module.verify_context


def inputs():
    candidates = [{'chunk_id': 'a', 'document_id': 'd1', 'token_count': 100, 'rank': 1, 'text': 'a'},
                  {'chunk_id': 'b', 'document_id': 'd1', 'token_count': 200, 'rank': 2, 'text': 'b'},
                  {'chunk_id': 'c', 'document_id': 'd1', 'token_count': 300, 'rank': 3, 'text': 'c'}]
    search = {'id': 's', 'snapshot_id': 'snapshot', 'query_hash': 'q', 'results': candidates}
    result = {'search_id': 's', 'snapshot_id': 'snapshot', 'query_hash': 'q', 'model': 'bge-reranker-v2-m3', 'mode': 'reranked',
              'context_chunk_ids': ['b','a'], 'context_tokens': 300, 'warnings': [], 'candidates': [
                  {'candidate': x, 'rerank_rank': rank, 'rerank_score': score, 'included': inc,
                   'exclusion_reason': None if inc else 'document_limit'}
                  for x,rank,score,inc in zip(candidates,[2,1,3],[0.8,0.9,0.7],[True,True,False])]}
    return result,search


def test_acceptance_accepts_bounded_canonical_context():
    result, search = inputs()
    assert checker()(result, search)['selected_chunks'] == 2


@pytest.mark.parametrize('fault',['foreign_source','altered_text','over_document_limit','wrong_total','fabricated_rank','selected_mismatch','nonfinite_score'])
def test_acceptance_rejects_context_integrity_failure(fault):
    result, search = inputs();result=copy.deepcopy(result)
    if fault=='foreign_source':result['candidates'][0]['candidate']['document_id']='foreign'
    if fault=='altered_text':result['candidates'][0]['candidate']['text']='unsupported replacement'
    if fault=='over_document_limit':
        result['candidates'][2].update(included=True,exclusion_reason=None)
        result['context_chunk_ids'].append('c');result['context_tokens']=600
    if fault=='wrong_total':result['context_tokens']=1
    if fault=='fabricated_rank':result['candidates'][0]['rerank_rank']=99
    if fault=='selected_mismatch':result['context_chunk_ids']=['a']
    if fault=='nonfinite_score':result['candidates'][0]['rerank_score']=float('nan')
    check=checker()
    with pytest.raises(AssertionError):check(result,search)
