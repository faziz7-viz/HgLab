"""Isolated PostgreSQL examples: Illustrative — not research evidence."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.config import Settings
from app.ingestion.artifacts import ArtifactStore
from app.ingestion.contracts import IngestionError, PARSER_VERSION
from app.ingestion.store import IngestionStore

TEXT = "Illustrative — not research evidence. " + "Repeated β text 🧬 with qualifying context. " * 250


def seed_source(settings, *, text=TEXT, metadata_changes=None, version_changes=None, span_changes=None, document_changes=None):
    """Insert a full pinned source, without publishing a fixture to the real Library."""
    store = IngestionStore(settings)
    store.initialize()
    doc, version, metadata_id, span_id = (uuid4() for _ in range(4))
    digest = ArtifactStore(settings.artifact_dir).put(text.encode())
    metadata = {"title":"Illustrative — not research evidence.", "publication_status":"not_checked", **(metadata_changes or {})}
    payload = {"id":str(version), "workspace_id":str(settings.workspace_id), "document_id":str(doc),
        "metadata_revision_id":str(metadata_id), "metadata":metadata, "parser_version":PARSER_VERSION,
        "parse_status":"parsed", "access_level":"full_text", "rights_status":"recorded",
        "rights":{"reuse_permitted":True,"license_label":"CC-BY-4.0","evidence_url":"https://www.ebi.ac.uk/illustrative"},
        "raw_text_hash":digest, "parsed_artifact_hash":digest, "warnings":[],
        "content_hash":digest,"artifact_uri":"sha256:"+digest,"acquired_at":datetime.now(timezone.utc).isoformat(),
        "source_url":"https://www.ebi.ac.uk/illustrative","supplements":[],
        "metadata_provenance":{"submitted":metadata,"extracted":metadata,"conflicts":[],
            "rights":{"status":"recorded","asserted":{"reuse_permitted":True,"license_label":"CC-BY-4.0","evidence_url":"https://www.ebi.ac.uk/illustrative"}}}}
    payload.update(version_changes or {})
    normalized = " ".join(text.split())
    span = {"id":str(span_id), "workspace_id":str(settings.workspace_id), "document_version_id":str(version),
        "parsed_artifact_hash":digest, "section_path":["Illustrative context"], "kind":"paragraph",
        "paragraph_id":"illustrative-1", "char_start":0,"char_end":len(text), "raw_text":text,
        "normalized_text":normalized,"normalized_text_hash":sha256(normalized.encode()).hexdigest()}
    span.update(span_changes or {})
    with store.connect() as c:
        c.execute("INSERT INTO documents(id,workspace_id,metadata,identity_status,state,latest_version_id,metadata_revision_id) VALUES(%s,%s,%s,'unverified',%s,%s,%s)",
            (doc,settings.workspace_id,Jsonb((document_changes or {}).get("metadata",metadata)),(document_changes or {}).get("state","parsed"),version,metadata_id))
        c.execute("INSERT INTO document_metadata_revisions(id,workspace_id,document_id,revision,metadata,provenance) VALUES(%s,%s,%s,1,%s,'{}')",(metadata_id,settings.workspace_id,doc,Jsonb(metadata)))
        c.execute("INSERT INTO document_versions(id,workspace_id,document_id,metadata_revision_id,content_hash,parser_version,payload) VALUES(%s,%s,%s,%s,%s,%s,%s)",(version,settings.workspace_id,doc,metadata_id,digest,PARSER_VERSION,Jsonb(payload)))
        c.execute("INSERT INTO source_spans(id,workspace_id,document_version_id,ordinal,payload) VALUES(%s,%s,%s,0,%s)",(span_id,settings.workspace_id,version,Jsonb(span)))
    return doc, version, span, digest


@pytest.fixture
def service(tmp_path):
    from app.chunking.service import ChunkingService
    settings=Settings(workspace_id=uuid4(),langsmith_enabled=False,artifact_dir=tmp_path)
    IngestionStore(settings).initialize()
    result=ChunkingService(settings)
    result.store.initialize()
    yield result
    with result.store.connect() as c:
        c.execute("DELETE FROM ingestion_workspaces WHERE id=%s",(settings.workspace_id,))


def config(**changes):
    from app.chunking.contracts import ChunkConfig
    return ChunkConfig(**changes)


def test_saved_chunks_reconstruct_unicode_sources_and_bound_context(service):
    doc, version, span, digest=seed_source(service.settings)
    built=service.build(doc,version,config())
    saved=built["chunk_set"]
    assert not built["reused"] and saved["indexing_status"]=="not_started"
    page=service.list_chunks(saved["id"],limit=2)
    assert len(page["items"])==2 and page["next_cursor"]=="2"
    next_page=service.list_chunks(saved["id"],cursor=2,limit=100)
    all_items=page["items"]+next_page["items"]
    assert len(all_items)==saved["chunk_count"]
    covered=set()
    for item in all_items:
        detail=service.detail(item["id"])
        chunk=detail["chunk"]
        assert len(detail["source_excerpts"])==len(chunk["span_mappings"])
        for mapping,excerpt in zip(chunk["span_mappings"],detail["source_excerpts"]):
            assert excerpt["text"]==chunk["text"][mapping["chunk_start"]:mapping["chunk_end"]]
            assert excerpt["text"]==TEXT[excerpt["artifact_start"]:excerpt["artifact_end"]]
            assert excerpt["text"]==excerpt["context_text"][excerpt["source_start"]-excerpt["context_start"]:excerpt["source_end"]-excerpt["context_start"]]
            assert len(excerpt["context_text"])<=len(excerpt["text"])+240
            assert excerpt["source_length"]==len(TEXT)
            covered.update(range(excerpt["source_start"],excerpt["source_end"]))
    assert covered==set(range(len(TEXT)))
    assert service.list_sets(doc,version)["items"]==[saved]


def test_concurrent_builds_reuse_immutable_sets_and_preserve_changed_config(service):
    doc,version,_,_=seed_source(service.settings)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:service.build(doc,version,config()),range(2)))
    assert results[0]["chunk_set"]==results[1]["chunk_set"]
    assert sorted(result["reused"] for result in results)==[False,True]
    changed=service.build(doc,version,config(max_tokens=300,overlap_tokens=50))["chunk_set"]
    assert changed["id"]!=results[0]["chunk_set"]["id"]
    assert len(service.list_sets(doc,version)["items"])==2
    chunk_id=service.list_chunks(changed["id"])["items"][0]["id"]
    for table,identity in [("chunk_sets",changed["id"]),("chunks",chunk_id)]:
        with pytest.raises(psycopg.Error,match="immutable"):
            with service.store.connect() as c:
                c.execute(f"UPDATE {table} SET payload=payload WHERE id=%s",(identity,))


@pytest.mark.parametrize("changes",[
    {"parse_status":"needs_review"},{"parse_status":"quarantined"},{"access_level":"metadata_only"},
    {"rights_status":"review_required"},{"rights":{"reuse_permitted":False}},
    {"metadata":{"publication_status":"retraction_notice"}},
    {"metadata":{"publication_status":"correction_notice"}},
    {"metadata":{"publication_status":"expression_of_concern"}},
])
def test_ineligible_pinned_versions_do_not_publish_sets(service,changes):
    doc,version,_,_=seed_source(service.settings,version_changes=changes)
    with pytest.raises(IngestionError,match="CHUNK_NOT_ELIGIBLE"):
        service.build(doc,version,config())
    assert service.list_sets(doc,version)["items"]==[]


def test_abstract_coverage_is_preserved(service):
    doc,version,_,_=seed_source(service.settings,version_changes={"access_level":"abstract_only"})
    assert service.build(doc,version,config())["chunk_set"]["coverage"]=="abstract_only"


@pytest.mark.parametrize("changes",[
    {"raw_text":"mismatching illustrative text"},{"char_start":1},
    {"workspace_id":str(uuid4())},{"document_version_id":str(uuid4())},
    {"parsed_artifact_hash":"0"*64},{"id":str(uuid4())},
])
def test_invalid_source_relationships_and_offsets_are_rejected(service,changes):
    doc,version,_,_=seed_source(service.settings,span_changes=changes)
    with pytest.raises(IngestionError,match="CHUNK_SOURCE_INVALID"):
        service.build(doc,version,config())
    assert service.list_sets(doc,version)["items"]==[]


def test_corrupt_artifact_is_rejected_before_reusing_saved_set(service):
    doc,version,_,digest=seed_source(service.settings)
    service.build(doc,version,config())
    ArtifactStore(service.settings.artifact_dir).path(digest).write_bytes(b"corrupt illustrative source")
    with pytest.raises(IngestionError,match="CHUNK_SOURCE_INVALID"):
        service.build(doc,version,config())


def test_input_character_limit_is_enforced_before_splitting(service):
    doc,version,_,_=seed_source(service.settings,text="x"*2_000_001)
    with pytest.raises(IngestionError,match="CHUNK_LIMIT_EXCEEDED"):
        service.build(doc,version,config())
    assert service.list_sets(doc,version)["items"]==[]


def test_all_read_and_build_relationships_are_workspace_scoped(service,tmp_path):
    from app.chunking.service import ChunkingService
    doc,version,_,_=seed_source(service.settings)
    saved=service.build(doc,version,config())["chunk_set"]
    chunk=service.list_chunks(saved["id"])["items"][0]
    other=ChunkingService(service.settings.model_copy(update={"workspace_id":uuid4()}))
    for operation in [lambda:other.build(doc,version,config()),lambda:other.list_sets(doc,version),lambda:other.list_chunks(saved["id"]),lambda:other.detail(chunk["id"]),lambda:service.build(uuid4(),version,config())]:
        with pytest.raises(IngestionError,match="NOT_FOUND"):
            operation()


def test_failed_chunk_publication_rolls_back_entire_set(service,monkeypatch):
    import app.chunking.service as module
    doc,version,_,_=seed_source(service.settings)
    original=module.split_source
    def invalid_mapping(**kwargs):
        chunk_set,chunks=original(**kwargs)
        chunks[0].span_mappings[0].source_end+=1
        return chunk_set,chunks
    monkeypatch.setattr(module,"split_source",invalid_mapping)
    with pytest.raises(IngestionError,match="CHUNK_SOURCE_INVALID"):
        service.build(doc,version,config())
    assert service.list_sets(doc,version)["items"]==[]


def test_failure_after_database_inserts_leaves_no_partial_set(service,monkeypatch):
    doc,version,_,_=seed_source(service.settings)
    publish=service.store.publish
    def interrupted(*args):
        publish(*args)
        raise RuntimeError("Illustrative interruption")
    monkeypatch.setattr(service.store,"publish",interrupted)
    with pytest.raises(RuntimeError,match="Illustrative interruption"):
        service.build(doc,version,config())
    assert service.list_sets(doc,version)["items"]==[]
    with service.store.connect() as c:
        assert c.execute("SELECT count(*) AS n FROM chunks WHERE workspace_id=%s",(service.settings.workspace_id,)).fetchone()["n"]==0


def test_source_span_and_output_chunk_caps_publish_nothing(service,monkeypatch):
    import app.chunking.service as module
    doc,version,span,_=seed_source(service.settings)
    with service.store.connect() as c:
        with c.cursor() as cursor:
            cursor.executemany("INSERT INTO source_spans(id,workspace_id,document_version_id,ordinal,payload) VALUES(%s,%s,%s,%s,%s)",
                [(uuid4(),service.settings.workspace_id,version,n,Jsonb(span)) for n in range(1,5001)])
    with pytest.raises(IngestionError,match="CHUNK_LIMIT_EXCEEDED"):
        service.build(doc,version,config())
    assert service.list_sets(doc,version)["items"]==[]
    doc,version,_,_=seed_source(service.settings,text="Illustrative — not research evidence.")
    original=module.split_source
    def too_many(**kwargs):
        saved,chunks=original(**kwargs)
        return saved,chunks*5001
    monkeypatch.setattr(module,"split_source",too_many)
    with pytest.raises(IngestionError,match="CHUNK_LIMIT_EXCEEDED"):
        service.build(doc,version,config())
    assert service.list_sets(doc,version)["items"]==[]


def test_current_known_publication_notice_blocks_historical_good_version(service):
    doc,version,_,_=seed_source(service.settings,document_changes={"metadata":{"publication_status":"retraction_notice"}})
    with pytest.raises(IngestionError,match="CHUNK_NOT_ELIGIBLE"):
        service.build(doc,version,config())


def test_cross_workspace_relationship_cannot_be_inserted_in_database(service):
    doc,version,_,_=seed_source(service.settings)
    saved=service.build(doc,version,config())["chunk_set"]
    chunk=service.detail(service.list_chunks(saved["id"])["items"][0]["id"])["chunk"]
    with pytest.raises(psycopg.IntegrityError):
        with service.store.connect() as c:
            c.execute("INSERT INTO chunks(id,workspace_id,document_id,document_version_id,chunk_set_id,ordinal,payload) VALUES(%s,%s,%s,%s,%s,4999,%s)",
                (uuid4(),uuid4(),doc,version,saved["id"],Jsonb(chunk)))


def test_table_header_repetitions_keep_exact_noncontiguous_excerpts(service):
    rows=[["Illustrative label","Value"]]+[[f"Illustrative row {n}","not research evidence"] for n in range(20)]
    text="\n".join("\t".join(row) for row in rows)
    doc,version,_,_=seed_source(service.settings,text=text,span_changes={"kind":"table","table_id":"illustrative-table","table_rows":rows,"table_header_rows":1})
    saved=service.build(doc,version,config(max_tokens=100,overlap_tokens=15))["chunk_set"]
    assert saved["chunk_count"]>1 and not saved["exclusions"]
    items=service.list_chunks(saved["id"],limit=100)["items"]
    assert items[1]["repeated_header_token_count"]>0
    detail=service.detail(items[1]["id"])
    mappings=detail["chunk"]["span_mappings"]
    assert mappings[0]["source_start"]==0
    assert mappings[1]["source_start"]>mappings[0]["source_end"]
    for mapping,excerpt in zip(mappings,detail["source_excerpts"]):
        assert excerpt["text"]==text[mapping["source_start"]:mapping["source_end"]]


def test_list_sets_is_bounded_without_mutating_older_saved_sets(service):
    doc,version,_,_=seed_source(service.settings,text="Illustrative — not research evidence.")
    oldest=None
    for maximum in range(100,201):
        saved=service.build(doc,version,config(max_tokens=maximum,overlap_tokens=0))["chunk_set"]
        oldest=oldest or saved
    listed=service.list_sets(doc,version)
    assert len(listed["items"])==100 and listed["next_cursor"] is None
    assert service.build(doc,version,config(max_tokens=100,overlap_tokens=0))=={"chunk_set":oldest,"reused":True}


@pytest.mark.parametrize("position",["prefix","suffix","between"])
def test_unmapped_nonseparator_artifact_text_prevents_publication(service,position):
    included="Illustrative — not research evidence. Included paragraph."
    missing="Unmapped qualification: the apparent effect is limited."
    prefix=missing+"\n\n" if position=="prefix" else ""
    raw=prefix+included+("\n\n"+missing if position!="prefix" else "")
    if position=="between":
        raw+="\n\nTail."
    doc,version,span,_=seed_source(service.settings,text=raw,span_changes={
        "char_start":len(prefix),"char_end":len(prefix)+len(included),"raw_text":included,
        "normalized_text":included,"normalized_text_hash":sha256(included.encode()).hexdigest()})
    if position=="between":
        tail=dict(span,id=str(uuid4()),raw_text="Tail.",normalized_text="Tail.",normalized_text_hash=sha256(b"Tail.").hexdigest(),char_start=len(raw)-5,char_end=len(raw))
        with service.store.connect() as c:
            c.execute("INSERT INTO source_spans(id,workspace_id,document_version_id,ordinal,payload) VALUES(%s,%s,%s,1,%s)",(tail["id"],service.settings.workspace_id,version,Jsonb(tail)))
    with pytest.raises(IngestionError,match="CHUNK_SOURCE_INVALID"):
        service.build(doc,version,config())
    assert service.list_sets(doc,version)["items"]==[]


def test_incomplete_mapping_coverage_is_rejected_even_with_matching_totals(service,monkeypatch):
    import app.chunking.service as module
    doc,version,_,_=seed_source(service.settings)
    original=module.split_source
    def missing_tail(**kwargs):
        saved,chunks=original(**kwargs)
        chunks=chunks[:-1]
        saved=saved.model_copy(update={"chunk_count":len(chunks),"total_text_tokens":sum(x.token_count for x in chunks),
            "total_embedding_input_tokens":sum(x.embedding_input_token_count for x in chunks),
            "total_overlap_tokens":sum(x.overlap_token_count+x.repeated_header_token_count for x in chunks)})
        return saved,chunks
    monkeypatch.setattr(module,"split_source",missing_tail)
    with pytest.raises(IngestionError,match="CHUNK_SOURCE_INVALID"):
        service.build(doc,version,config())
    assert service.list_sets(doc,version)["items"]==[]


def test_excluded_span_cannot_also_supply_chunk_mappings(service,monkeypatch):
    import app.chunking.service as module
    from app.chunking.contracts import ExcludedSpan
    doc,version,span,_=seed_source(service.settings)
    original=module.split_source
    def excluded_and_included(**kwargs):
        saved,chunks=original(**kwargs)
        saved.exclusions.append(ExcludedSpan(source_span_id=span["id"],section_path=span["section_path"],reason="Illustrative exclusion"))
        return saved,chunks
    monkeypatch.setattr(module,"split_source",excluded_and_included)
    with pytest.raises(IngestionError,match="CHUNK_SOURCE_INVALID"):
        service.build(doc,version,config())
