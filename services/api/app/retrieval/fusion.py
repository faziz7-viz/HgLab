"""Equal-weight reciprocal rank fusion of bounded ordered chunk identities."""
from fractions import Fraction


def _branch_ranks(ids: list[str]) -> dict[str, int]:
    if not isinstance(ids, list) or len(ids) > 80:
        raise ValueError("A branch must be a bounded list of chunk identifiers")
    ranks = {}
    for chunk_id in ids:
        if not isinstance(chunk_id, str) or not chunk_id or len(chunk_id) > 128:
            raise ValueError("Invalid chunk identifier")
        if chunk_id not in ranks:
            ranks[chunk_id] = len(ranks) + 1
    if len(ranks) > 40:
        raise ValueError("A branch cannot contain more than 40 distinct chunks")
    return ranks


def reciprocal_rank_fusion(
    dense_ids: list[str], lexical_ids: list[str], k: int = 60, limit: int = 80,
) -> list[dict]:
    if type(k) is not int or not 1 <= k <= 200:
        raise ValueError("RRF k must be an integer from 1 to 200")
    if type(limit) is not int or not 1 <= limit <= 80:
        raise ValueError("Fusion limit must be an integer from 1 to 80")
    dense_ranks = _branch_ranks(dense_ids)
    lexical_ranks = _branch_ranks(lexical_ids)
    hits = []
    for chunk_id in dense_ranks.keys() | lexical_ranks.keys():
        dense_rank = dense_ranks.get(chunk_id)
        lexical_rank = lexical_ranks.get(chunk_id)
        score = Fraction(0)
        if dense_rank is not None:
            score += Fraction(1, k + dense_rank)
        if lexical_rank is not None:
            score += Fraction(1, k + lexical_rank)
        hits.append({"chunk_id": chunk_id, "score": score,
                     "dense_rank": dense_rank, "lexical_rank": lexical_rank})
    # Compare exact sums so float rounding cannot override the ID tie-break.
    hits.sort(key=lambda hit: (-hit["score"], hit["chunk_id"]))
    return [
        dict(hit, score=float(hit["score"]), rank=rank)
        for rank, hit in enumerate(hits[:limit], start=1)
    ]
