"""Hand-computed RRF cases, with no providers or database."""
import pytest

from app.retrieval.fusion import reciprocal_rank_fusion


def test_equal_weight_rrf_uses_one_based_ranks_and_id_tie_break():
    hits = reciprocal_rank_fusion(["b", "a"], ["a", "b"])
    assert [hit["chunk_id"] for hit in hits] == ["a", "b"]
    assert [hit["rank"] for hit in hits] == [1, 2]
    assert hits[0]["score"] == pytest.approx(1 / 61 + 1 / 62)
    assert hits[1]["score"] == hits[0]["score"]
    assert hits[0]["dense_rank"] == 2
    assert hits[0]["lexical_rank"] == 1


def test_missing_branch_contributes_zero_and_empty_union_stays_empty():
    assert reciprocal_rank_fusion([], ["a"]) == [
        {"chunk_id": "a", "rank": 1, "score": 1 / 61,
         "dense_rank": None, "lexical_rank": 1}
    ]
    assert reciprocal_rank_fusion([], []) == []


def test_first_occurrence_dedup_does_not_vote_or_consume_rank_twice():
    hits = reciprocal_rank_fusion(["a", "a", "b"], ["b", "b"])
    assert hits == [
        {"chunk_id": "b", "rank": 1, "score": 123 / 3782,
         "dense_rank": 2, "lexical_rank": 1},
        {"chunk_id": "a", "rank": 2, "score": 1 / 61,
         "dense_rank": 1, "lexical_rank": None},
    ]


def test_custom_k_and_limit_are_applied_after_fusion():
    assert reciprocal_rank_fusion(["b", "a"], ["a"], k=1, limit=1) == [
        {"chunk_id": "a", "rank": 1, "score": 5 / 6,
         "dense_rank": 2, "lexical_rank": 1}
    ]


@pytest.mark.parametrize("name,value", [
    ("k", 0), ("k", 201), ("k", True), ("k", 60.0), ("k", "60"),
    ("limit", 0), ("limit", 81), ("limit", False), ("limit", 1.0), ("limit", "1"),
])
def test_rrf_rejects_invalid_integer_settings(name, value):
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([], [], **{name: value})


@pytest.mark.parametrize("branch", [None, "abc", [1], [""], [True], [str(i) for i in range(41)], ["a"] * 81])
def test_rrf_rejects_invalid_or_unbounded_branch_ranks(branch):
    with pytest.raises(ValueError):
        reciprocal_rank_fusion(branch, [])
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([], branch)


def test_maximum_parameters_and_forty_unique_branch_ranks_are_supported():
    hits = reciprocal_rank_fusion([str(i) for i in range(40)], [], k=200, limit=80)
    assert len(hits) == 40
    assert hits[-1]["dense_rank"] == 40
    assert hits[-1]["score"] == 1 / 240


def test_eighty_raw_duplicates_do_not_create_unbounded_branch_ranks():
    hits = reciprocal_rank_fusion(["a"] * 80, [])
    assert hits == [{"chunk_id": "a", "rank": 1, "score": 1 / 61,
                     "dense_rank": 1, "lexical_rank": None}]


@pytest.mark.parametrize("limit", [80, 1])
def test_default_rrf_exact_score_tie_uses_chunk_id_before_truncation(limit):
    # a: 1/72 + 1/88 = 5/198; z: 1/66 + 1/99 = 5/198.
    # Distinct denominators make float addition differ by one ULP.
    dense_ids = [f"d{rank}" for rank in range(1, 40)]
    lexical_ids = [f"l{rank}" for rank in range(1, 40)]
    dense_ids[5], dense_ids[11] = "z", "a"
    lexical_ids[27], lexical_ids[38] = "a", "z"

    hits = reciprocal_rank_fusion(dense_ids, lexical_ids, limit=limit)

    assert hits[0]["chunk_id"] == "a"
    assert hits[0]["rank"] == 1
    assert hits[0]["dense_rank"] == 12
    assert hits[0]["lexical_rank"] == 28
    assert hits[0]["score"] == 5 / 198
    assert isinstance(hits[0]["score"], float)
    if limit == 80:
        assert hits[1]["chunk_id"] == "z"
        assert hits[1]["rank"] == 2
        assert hits[1]["score"] == hits[0]["score"]
    else:
        assert len(hits) == 1
