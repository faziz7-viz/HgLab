"""Pure filter contracts; SQL equivalence is exercised by backend DB tests."""
import pytest
from pydantic import ValidationError

from app.retrieval.filters import (
    FilterSpec, compile_pinecone, compile_sql, matches_metadata,
    project_metadata, scope_counts,
)


def item(document="doc-a", chunk="chunk-a", coverage="full_text", **metadata):
    return {"chunk": {"id": chunk, "document_id": document},
            "member": {"document_id": document, "coverage": coverage},
            "metadata": metadata}


def test_filter_defaults_and_canonical_lists_bind_equivalent_requests():
    assert FilterSpec().model_dump() == {
        "year_min": None, "year_max": None, "source_types": [],
        "full_text_only": False, "human_status": None, "target_ids": [],
        "phenotype_ids": [], "ancestries": [], "include_unknown": False,
    }
    spec = FilterSpec(source_types=["review", "abstract", "review"],
                      target_ids=[" HSD17B13 ", "hsd17b13", "ENSG2"],
                      phenotype_ids=["MONDO:1", "mondo:1"],
                      ancestries=["European", "european"])
    assert spec.source_types == ["abstract", "review"]
    assert spec.target_ids == ["ensg2", "hsd17b13"]
    assert spec.phenotype_ids == ["mondo:1"]
    assert spec.ancestries == ["european"]


@pytest.mark.parametrize("values", [
    {"year_min": 1599}, {"year_max": 2201}, {"year_min": 2025, "year_max": 2024},
    {"year_min": True}, {"year_max": "2020"}, {"year_min": 2020.0},
    {"full_text_only": 1}, {"include_unknown": "true"},
    {"source_types": ["unknown"]}, {"source_types": "review"},
    {"human_status": "unknown"}, {"target_ids": [1]}, {"target_ids": ("x",)},
    {"ancestries": [" "]}, {"phenotype_ids": ["x" * 101]},
    {"target_ids": ["x"] * 21}, {"target_ids": ["x\ny"]},
    {"target_ids": ["x\u200by"]}, {"target_ids": ["sk-" + "A" * 25]},
    {"external_context": True},
])
def test_filters_reject_contradictions_types_bounds_and_unsafe_values(values):
    with pytest.raises(ValidationError):
        FilterSpec(**values)


def test_year_boundaries_are_inclusive():
    spec = FilterSpec(year_min=1600, year_max=2200)
    assert matches_metadata({"publication_year": 1600}, spec)
    assert matches_metadata({"publication_year": 2200}, spec)
    assert not matches_metadata({"publication_year": 1599}, spec)


def test_projection_uses_selected_coverage_and_never_infers_reviewed_annotations():
    original = item(publication_year=2022, source_type="review",
                    title="Human HSD17B13 European")
    original["metadata"]["coverage"] = "abstract_only"
    projected = project_metadata(original)
    assert projected == {
        "publication_year": 2022, "source_type": "review", "coverage": "full_text",
        "human_status": None, "target_ids": None, "phenotype_ids": None, "ancestries": None,
    }


@pytest.mark.parametrize("raw", [{}, {"publication_year": True, "source_type": "unknown"},
    {"publication_year": "2020", "human_status": "unknown", "target_ids": []},
    {"publication_year": 1599, "phenotype_ids": [1], "ancestries": "European"}])
def test_projection_normalizes_missing_invalid_and_empty_values_to_null(raw):
    projected = project_metadata(item(**raw))
    assert projected == {
        "publication_year": None, "source_type": None, "coverage": "full_text",
        "human_status": None, "target_ids": None, "phenotype_ids": None, "ancestries": None,
    }


def test_projection_normalizes_explicit_reviewed_annotations_without_mutating_input():
    original = item(human_status="human", target_ids=["GENE2", "gene1", "GENE2"],
                    phenotype_ids=["MONDO:1"], ancestries=[" European "])
    assert project_metadata(original) == {
        "publication_year": None, "source_type": None, "coverage": "full_text",
        "human_status": "human", "target_ids": ["gene1", "gene2"],
        "phenotype_ids": ["mondo:1"], "ancestries": ["european"],
    }
    assert original["metadata"]["target_ids"] == ["GENE2", "gene1", "GENE2"]


@pytest.mark.parametrize("constraint", [
    {"year_min": 2020}, {"year_max": 2020}, {"source_types": ["review"]},
    {"human_status": "human"}, {"target_ids": ["gene1"]},
    {"phenotype_ids": ["mondo:1"]}, {"ancestries": ["european"]},
])
def test_restrictive_unknowns_are_excluded_only_until_explicitly_included(constraint):
    metadata = project_metadata(item())
    assert not matches_metadata(metadata, FilterSpec(**constraint))
    assert matches_metadata(metadata, FilterSpec(**constraint, include_unknown=True))


def test_any_match_within_lists_but_and_between_constraints():
    metadata = project_metadata(item(publication_year=2021, source_type="review",
        human_status="human", target_ids=["gene1"], phenotype_ids=["mondo:1"],
        ancestries=["european"]))
    spec = FilterSpec(year_min=2020, year_max=2022, source_types=["abstract", "review"],
        human_status="human", target_ids=["gene0", "gene1"],
        phenotype_ids=["mondo:1", "mondo:2"], ancestries=["asian", "european"])
    assert matches_metadata(metadata, spec)
    assert not matches_metadata(metadata, spec.model_copy(update={"target_ids": ["gene0"]}))
    assert not matches_metadata(metadata, spec.model_copy(update={"human_status": "nonhuman", "include_unknown": True}))


def test_include_unknown_never_relaxes_full_text_coverage_or_known_mismatches():
    spec = FilterSpec(year_min=2020, full_text_only=True, include_unknown=True)
    assert not matches_metadata(project_metadata(item(coverage="abstract_only")), spec)
    assert not matches_metadata(project_metadata(item(publication_year=2010)), spec)
    assert matches_metadata(project_metadata(item()), spec)


def test_scope_counts_use_document_and_chunk_units_and_exclude_known_mismatches():
    items = [item("a", "a1"), item("a", "a2"),
             item("b", "b1", publication_year=2021, source_type="review"),
             item("c", "c1", publication_year=2010),
             item("d", "d1", publication_year=2021, source_type="abstract")]
    spec = FilterSpec(year_min=2020, source_types=["review"])
    assert scope_counts(items, spec) == {
        "total_documents": 4, "total_chunks": 5, "eligible_documents": 1,
        "eligible_chunks": 1, "excluded_unknown_documents": 1, "excluded_unknown_chunks": 2,
    }
    assert scope_counts(items, spec.model_copy(update={"include_unknown": True})) == {
        "total_documents": 4, "total_chunks": 5, "eligible_documents": 2,
        "eligible_chunks": 3, "excluded_unknown_documents": 0, "excluded_unknown_chunks": 0,
    }
    assert scope_counts([], spec) == {
        "total_documents": 0, "total_chunks": 0, "eligible_documents": 0,
        "eligible_chunks": 0, "excluded_unknown_documents": 0, "excluded_unknown_chunks": 0,
    }


def test_sql_is_fixed_column_parameterized_and_binds_all_constraints():
    spec = FilterSpec(year_min=2020, year_max=2024, source_types=["review"],
        full_text_only=True, human_status="human", target_ids=["gene' OR true --"],
        phenotype_ids=["mondo:1"], ancestries=["european"])
    predicate, params = compile_sql(spec)
    assert isinstance(predicate, str) and isinstance(params, list)
    assert predicate.count("%s") == len(params)
    assert "metadata" in predicate
    assert "2020" not in predicate and "2024" not in predicate
    assert "gene' OR true --" not in predicate
    assert params == [2020, 2024, ["review"], "full_text", "human",
                      ["gene' or true --"], ["mondo:1"], ["european"]]
    assert compile_sql(FilterSpec()) == ("TRUE", [])
    unknown_sql, unknown_params = compile_sql(spec.model_copy(update={"include_unknown": True}))
    assert "IS NULL" in unknown_sql
    assert unknown_params == params


def test_pinecone_scope_is_mandatory_exact_and_canonical():
    assert compile_pinecone("workspace", "generation", ["v2", "v1", "v2"], ["c2", "c1", "c2"]) == {
        "workspace_id": {"$eq": "workspace"}, "generation_id": {"$eq": "generation"},
        "version_id": {"$in": ["v1", "v2"]}, "eligibility_state": {"$eq": "eligible"},
        "chunk_id": {"$in": ["c1", "c2"]},
    }


@pytest.mark.parametrize("args", [
    ("w", "g", ["v"], []), ("", "g", ["v"], ["c"]),
    ("w", "", ["v"], ["c"]), ("w", "g", [], ["c"]),
    ("w", "g", [""], ["c"]), ("w", "g", ["v"], [None]),
    ("w", "g", ["v"], [str(i) for i in range(5001)]),
])
def test_pinecone_rejects_empty_or_unbounded_scope(args):
    with pytest.raises(ValueError):
        compile_pinecone(*args)


def test_variant_and_study_constraints_are_explicit_shared_and_backwards_compatible():
    prior = FilterSpec().model_dump()
    assert "variant_ids" not in prior and "study_types" not in prior
    spec = FilterSpec(variant_ids=[" RS123 ", "rs123"], study_types=["Case-Control"])
    assert spec.model_dump() == {**prior, "variant_ids":["rs123"], "study_types":["case-control"]}
    metadata = project_metadata(item(variant_ids=["rs123"],study_types=["Case-Control"]))
    assert matches_metadata(metadata, spec)
    assert not matches_metadata({**metadata, "variant_ids":["rs456"]}, spec)
    assert not matches_metadata({}, spec)
    assert matches_metadata({}, spec.model_copy(update={"include_unknown":True}))
    predicate, values = compile_sql(spec)
    assert "metadata->'variant_ids'" in predicate and "metadata->'study_types'" in predicate
    assert values == [["rs123"], ["case-control"]]
    assert "variant_ids" not in project_metadata(item())  # Preserve the immutable pre-M16 lexical hash.
