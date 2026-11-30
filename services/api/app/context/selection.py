import math
from app.chunking.splitter import count_tokens
from app.retrieval.providers import RetrievalError

class InvalidRerank(ValueError):
    pass

def parse_ranking(response, count):
    if not isinstance(response, dict) or response.get('model') != 'bge-reranker-v2-m3': raise InvalidRerank()
    data = response.get('data')
    if not isinstance(data, list) or not data or len(data) > min(10, count):
        raise InvalidRerank()
    scores = {}
    for hit in data:
        if not isinstance(hit, dict): raise InvalidRerank()
        index, score = hit.get('index'), hit.get('score')
        if type(index) is not int or not 0 <= index < count or index in scores or type(score) not in (int, float) or not math.isfinite(score):
            raise InvalidRerank()
        scores[index] = float(score)
    return scores

def select(candidates, scores):
    if any(candidate.get('token_count') != count_tokens(candidate['text']) for candidate in candidates):
        raise RetrievalError('FILTER_SCOPE_MISMATCH')
    # Fused rank is preserved in the table; equal rerank scores use canonical IDs.
    order = (sorted(scores, key=lambda i: (-scores[i], candidates[i]['chunk_id']))
             if scores is not None else list(range(len(candidates))))
    ranks = {index: rank for rank, index in enumerate(order, 1)} if scores is not None else {}
    selected, documents, tokens, reasons = [], {}, 0, {}
    for index in order:
        candidate = candidates[index]
        n = count_tokens(candidate['text'])
        if len(selected) >= 8: reason = 'chunk_limit'
        elif documents.get(candidate['document_id'], 0) >= 2: reason = 'document_limit'
        elif tokens + n > 6000: reason = 'token_budget'
        else:
            reason = None
            selected.append(candidate['chunk_id'])
            documents[candidate['document_id']] = documents.get(candidate['document_id'], 0) + 1
            tokens += n
        reasons[index] = reason
    rows = []
    for i, candidate in enumerate(candidates):
        reason = reasons.get(i, 'not_in_rerank_top_n')
        rows.append({'candidate': candidate, 'rerank_rank': ranks.get(i), 'rerank_score': scores.get(i) if scores is not None else None,
                     'included': i in reasons and reason is None, 'exclusion_reason': reason})
    return rows, selected, tokens
