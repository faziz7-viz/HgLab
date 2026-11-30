"""Verify M04 through the local web proxy and disposable PostgreSQL fixtures.

Run from services/api: uv run python ../../scripts/m04_smoke.py
No network acquisition, model calls, embeddings, or provider tracing are used.
Only the pinned real P06 version is chunked in the user's Library. All synthetic
text is labeled Illustrative — not research evidence and deleted in finally.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
import tiktoken
from importlib.metadata import version as package_version

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

from app.chunking.contracts import ChunkConfig
from app.chunking.service import ChunkingService
from app.config import Settings
from app.ingestion.artifacts import ArtifactStore
from app.ingestion.contracts import ImportInput
from app.ingestion.store import IngestionStore
from chunk_fixture import load_boundary_fixture, load_boundary_fixture_spec

BASE = "http://127.0.0.1:3000"
DOCUMENT = "2c6dc7b6-6730-45f1-aa73-c37d6bb931b3"
VERSION = "261b64b3-cf6d-4cac-bf0f-bb8ab717bf4b"
LABEL = "Illustrative — not research evidence."
ENCODING = tiktoken.get_encoding("cl100k_base")


def count_tokens(text):
    # Remeasure independently from the production splitter helper.
    return len(ENCODING.encode_ordinary(text))


def exchange(client, path, body=None):
    response = client.request("GET" if body is None else "POST", path, json=body)
    assert response.status_code == 200, f"Local chunk endpoint returned HTTP {response.status_code}"
    return response.json()


def all_pages(fetch):
    items, cursor = [], None
    seen = set()
    while True:
        page = fetch(cursor)
        items.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return items
        assert cursor not in seen, "Pagination did not progress"
        seen.add(cursor)


def verify_snapshot(saved, items, fetch_detail, spans, raw):
    """Independently remeasure persisted text and reconstruct every mapped range."""
    assert len(items) == saved["chunk_count"]
    assert [item["ordinal"] for item in items] == list(range(len(items)))
    assert saved["indexing_status"] == "not_started"
    assert sha256(raw.encode()).hexdigest() == saved["parsed_artifact_hash"]
    sources = {span["id"]:span for span in spans}
    excluded = {item["source_span_id"] for item in saved["exclusions"]}
    excluded_tables = {item["table_id"] for item in saved["exclusions"] if item["table_id"]}
    assert excluded <= sources.keys()
    covered = {identity:bytearray(len(span["raw_text"])) for identity,span in sources.items() if identity not in excluded}
    mapped_characters, chunks = 0, []
    for item in items:
        result = fetch_detail(item["id"])
        chunk = result["chunk"]
        chunks.append(chunk)
        assert chunk["id"] == item["id"] and chunk["chunk_set_id"] == saved["id"]
        assert chunk["document_version_id"] == saved["document_version_id"]
        assert chunk["workspace_id"] == saved["workspace_id"]
        assert chunk["config_hash"] == saved["config_hash"]
        assert chunk["token_count"] == count_tokens(chunk["text"]) <= saved["config"]["max_tokens"]
        assert chunk["overlap_token_count"] <= saved["config"]["overlap_tokens"]
        assert chunk["repeated_header_token_count"] <= saved["config"]["overlap_tokens"]
        assert chunk["embedding_input_token_count"] == count_tokens(chunk["embedding_input"])
        assert sha256(chunk["text"].encode()).hexdigest() == chunk["text_hash"]
        assert sha256(chunk["embedding_input"].encode()).hexdigest() == chunk["embedding_input_hash"]
        if chunk["table_id"] in excluded_tables:
            assert not chunk["quantitative_extraction_eligible"]
        reconstructed = [None] * len(chunk["text"])
        assert len(chunk["span_mappings"]) == len(result["source_excerpts"])
        for mapping,excerpt in zip(chunk["span_mappings"],result["source_excerpts"]):
            source = sources[mapping["source_span_id"]]
            assert source["id"] not in excluded
            a,b = mapping["source_start"],mapping["source_end"]
            x,y = mapping["chunk_start"],mapping["chunk_end"]
            assert 0 <= a < b <= len(source["raw_text"]) and 0 <= x < y <= len(chunk["text"])
            assert source["section_path"] == chunk["section_path"]
            text = source["raw_text"][a:b]
            assert text == chunk["text"][x:y] == excerpt["text"]
            assert raw[source["char_start"]:source["char_end"]] == source["raw_text"]
            assert (excerpt["source_start"],excerpt["source_end"]) == (a,b)
            assert (excerpt["artifact_start"],excerpt["artifact_end"]) == (source["char_start"]+a,source["char_start"]+b)
            assert raw[excerpt["artifact_start"]:excerpt["artifact_end"]] == text
            assert excerpt["source_span_id"] == source["id"]
            assert excerpt["source_length"] == len(source["raw_text"])
            context_start = max(0,a-120)
            assert excerpt["context_start"] == context_start
            assert excerpt["context_text"] == source["raw_text"][context_start:min(len(source["raw_text"]),b+120)]
            assert all(value is None for value in reconstructed[x:y])
            reconstructed[x:y] = list(text)
            covered[source["id"]][a:b] = b"\1" * (b-a)
            mapped_characters += b-a
        for generated in chunk["generated_ranges"]:
            a,b = generated["chunk_start"],generated["chunk_end"]
            assert chunk["text"][a:b].isspace()
            assert all(value is None for value in reconstructed[a:b])
            reconstructed[a:b] = list(chunk["text"][a:b])
        assert all(value is not None for value in reconstructed)
        assert "".join(reconstructed) == chunk["text"]
    assert all(all(positions) for positions in covered.values()), "Included source characters were omitted"
    assert saved["total_text_tokens"] == sum(chunk["token_count"] for chunk in chunks)
    assert saved["total_embedding_input_tokens"] == sum(chunk["embedding_input_token_count"] for chunk in chunks)
    assert saved["total_overlap_tokens"] == sum(chunk["overlap_token_count"]+chunk["repeated_header_token_count"] for chunk in chunks)
    unique_characters = sum(len(positions) for positions in covered.values())
    summary = {"chunk_set_id":saved["id"], "config":saved["config"], "chunk_count":len(chunks),
        "parsed_artifact_hash":saved["parsed_artifact_hash"], "source_span_count":len(spans),
        "excluded_span_count":len(excluded), "exclusions":saved["exclusions"],
        "unique_source_characters":unique_characters,"included_source_character_coverage":1.0,
        "excluded_source_characters":sum(len(sources[identity]["raw_text"]) for identity in excluded),
        "mapped_source_characters":mapped_characters,"repeated_source_characters":mapped_characters-unique_characters,
        "text_tokens":saved["total_text_tokens"], "embedding_input_tokens":saved["total_embedding_input_tokens"],
        "overlap_tokens":sum(chunk["overlap_token_count"] for chunk in chunks),
        "repeated_header_tokens":sum(chunk["repeated_header_token_count"] for chunk in chunks),
        "duplicate_token_ratio":round(saved["total_overlap_tokens"]/saved["total_text_tokens"],6) if saved["total_text_tokens"] else 0,
        "maximum_actual_chunk_tokens":max((chunk["token_count"] for chunk in chunks),default=0),
        "exact_reconstruction_hashes_and_counts":"passed", "bounded_source_context":"passed"}
    return summary,chunks


def inspect_samples(chunks, *, fixture=False):
    groups = {}
    for chunk in chunks:
        if chunk["kind"] == "text" and not chunk["table_id"]:
            groups.setdefault(tuple(chunk["section_path"]),[]).append(chunk)
    long = groups[("Long section",)] if fixture else max(groups.values(),key=len)
    short = next(chunk for chunk in chunks if chunk["section_path"] == ["Short section"]) if fixture else min((chunk for chunk in chunks if chunk["kind"]=="text"),key=lambda chunk:chunk["token_count"])
    if fixture:
        assert len(long) >= 3 and short["overlap_token_count"] == 0
    samples = {"long_first":long[0],"long_middle":long[len(long)//2],"long_final":long[-1],"short_section":short}
    tables = [chunk for chunk in chunks if chunk["kind"]=="table"]
    if fixture:
        assert tables
        if len(tables) > 1:
            assert tables[1]["repeated_header_token_count"] > 0
        assert all(chunk["quantitative_extraction_eligible"] for chunk in tables)
        assert any(not chunk["quantitative_extraction_eligible"] for chunk in chunks if chunk["table_id"]=="illustrative-unsafe")
    if tables:
        samples.update(safe_table_first=tables[0],safe_table_final=tables[-1])
    return {key:{"chunk_id":chunk["id"],"ordinal":chunk["ordinal"],"section_path":chunk["section_path"],"token_count":chunk["token_count"],"overlap_token_count":chunk["overlap_token_count"],"repeated_header_token_count":chunk["repeated_header_token_count"]} for key,chunk in samples.items()}


def verify_real():
    settings = Settings()
    with httpx.Client(base_url=BASE,timeout=60,headers={"Origin":BASE}) as client:
        original = exchange(client,f"/api/documents/{DOCUMENT}")
        version = next(item for item in original["versions"] if item["id"]==VERSION)
        assert version["access_level"] == "full_text" and version["parse_status"] == "parsed"
        body = {"version_id":VERSION,"config":{"max_tokens":500,"overlap_tokens":75}}
        saved = exchange(client,f"/api/documents/{DOCUMENT}/chunk-sets",body)["chunk_set"]
        assert saved["document_id"] == DOCUMENT and saved["document_version_id"] == VERSION
        items = all_pages(lambda cursor:exchange(client,f"/api/chunk-sets/{saved['id']}/chunks?limit=100&cursor={cursor or 0}"))
        spans = all_pages(lambda cursor:exchange(client,f"/api/documents/{DOCUMENT}/spans?version_id={VERSION}&limit=100"+(f"&cursor={cursor}" if cursor is not None else "")))
        raw = ArtifactStore(settings.artifact_dir).read(version["parsed_artifact_hash"]).decode()
        summary,chunks = verify_snapshot(saved,items,lambda identity:exchange(client,f"/api/chunks/{identity}"),spans,raw)
        repeated = exchange(client,f"/api/documents/{DOCUMENT}/chunk-sets",body)
        assert repeated == {"chunk_set":saved,"reused":True}
        assert saved in exchange(client,f"/api/documents/{DOCUMENT}/chunk-sets?version_id={VERSION}")["items"]
        assert len(saved["exclusions"]) == 3, "Pinned P06 complex tables must remain excluded"
        after = exchange(client,f"/api/documents/{DOCUMENT}")
        assert after == original, "Chunking changed the source document or versions"
        summary.update(document_id=DOCUMENT,document_version_id=VERSION,reused_same_snapshot=True,
            source_document_unchanged=True,inspection_samples=inspect_samples(chunks),method="HTTP through local Next.js proxy on port 3000")
        return summary


def seed_fixture(settings):
    parsed = load_boundary_fixture()
    store = IngestionStore(settings)
    store.initialize()
    artifacts = ArtifactStore(settings.artifact_dir)
    body = ImportInput(kind="url",source_url="https://www.ebi.ac.uk/illustrative-m04-fixture",public_confirmed=True,
        metadata=parsed.metadata,rights={"reuse_permitted":True,"license_label":"Original illustrative test fixture",
            "evidence_url":"https://www.ebi.ac.uk/illustrative-m04-fixture","statement":LABEL})
    payload = {"input":body.model_dump(mode="json")}
    encoded = parsed.model_dump_json().encode()
    accepted = store.accept(payload,sha256(encoded).hexdigest(),str(uuid4()),False)
    job = store.job(accepted["job_id"],private=True)
    metadata = parsed.metadata.model_dump(mode="json")
    rights = body.rights.model_dump(mode="json")
    checkpoint = {"content_hash":artifacts.put(encoded),"raw_text_hash":artifacts.put(parsed.raw_text.encode()),
        "normalized_text_hash":artifacts.put(parsed.normalized_text.encode()),"acquired_at":datetime.now(timezone.utc).isoformat(),"source_url":body.source_url}
    provenance = {"submitted":metadata,"extracted":metadata,"conflicts":[],"rights":{"asserted":rights,"status":"recorded"}}
    store.publish(job,parsed,checkpoint,metadata,provenance,rights)
    published = store.job(accepted["job_id"])
    assert published["status"] == "succeeded"
    spans = all_pages(lambda cursor:store.spans(published["document_id"],published["version_id"],cursor=cursor,limit=100))
    return store,published["document_id"],published["version_id"],spans,parsed.raw_text


def verify_fixtures():
    with TemporaryDirectory(prefix="m04-fixture-") as directory:
        settings = Settings(workspace_id=uuid4(),langsmith_enabled=False,artifact_dir=Path(directory))
        assert settings.workspace_id != Settings().workspace_id
        source_store = IngestionStore(settings)
        source_store.initialize()
        service = ChunkingService(settings)
        service.store.initialize()
        report = {"label":LABEL,"workspace_id":str(settings.workspace_id),"method":"Production ingestion publication and chunk service; isolated PostgreSQL workspace and temporary artifacts","configurations":[]}
        try:
            source_store,document,version,spans,raw = seed_fixture(settings)
            saved_sets, saved_details = [], {}
            markers = load_boundary_fixture_spec()["semantic_boundary"]["markers"]
            assert all(raw.count(marker)==1 for marker in markers)
            report["semantic_boundary"] = {"description":load_boundary_fixture_spec()["semantic_boundary"]["description"],
                "tokens_between_markers":count_tokens(raw[raw.index(markers[0])+len(markers[0]):raw.index(markers[1])]),
                "retrieval_quality_measured":False}
            for maximum,overlap in [(500,75),(300,50),(800,100)]:
                config = ChunkConfig(max_tokens=maximum,overlap_tokens=overlap)
                built = service.build(document,version,config)
                assert not built["reused"]
                saved = built["chunk_set"]
                saved_sets.append(saved)
                items = all_pages(lambda cursor:service.list_chunks(saved["id"],cursor=int(cursor or 0),limit=100))
                summary,chunks = verify_snapshot(saved,items,service.detail,spans,raw)
                saved_details[saved["id"]] = {chunk["id"]:service.detail(chunk["id"]) for chunk in chunks}
                assert not any(all(marker in chunk["text"] for marker in markers) for chunk in chunks)
                summary["semantic_markers_share_chunk"] = False
                summary["semantic_marker_chunks"] = {marker:[chunk["id"] for chunk in chunks if marker in chunk["text"]] for marker in markers}
                assert all(summary["semantic_marker_chunks"].values())
                summary["inspection_samples"] = inspect_samples(chunks,fixture=True)
                if maximum == 500:
                    assert sum(chunk["kind"]=="table" for chunk in chunks)>1
                assert service.build(document,version,config) == {"chunk_set":saved,"reused":True}
                report["configurations"].append(summary)
            listed = service.list_sets(document,version)["items"]
            assert len(listed)==3 and len({saved["id"] for saved in saved_sets})==3
            assert {saved["id"]:saved for saved in listed} == {saved["id"]:saved for saved in saved_sets}
            for details in saved_details.values():
                for identity,before in details.items():
                    assert service.detail(identity)==before
            report["distinct_configurations_preserved"] = True
            report["old_snapshots_unchanged"] = True
            report["status"] = "passed"
        finally:
            with source_store.connect() as connection:
                connection.execute("DELETE FROM ingestion_workspaces WHERE id=%s",(settings.workspace_id,))
            with source_store.connect() as connection:
                assert not connection.execute("SELECT id FROM ingestion_workspaces WHERE id=%s",(settings.workspace_id,)).fetchone()
            report["disposable_workspace_deleted"] = True
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-only",action="store_true",help="Verify isolated fixtures before local web services are restarted.")
    args = parser.parse_args()
    assert package_version("tiktoken") == "0.14.0"
    report = {"checked_at":datetime.now(timezone.utc).isoformat(),"status":"passed", "model_or_embedding_calls":0,
        "mode":"fixtures_only" if args.fixture_only else "live_and_fixtures",
        "duplicate_token_ratio_definition":"Sum of measured narrative overlap and repeated-header token counts divided by total chunk text tokens; not an additive unique-token calculation.",
        "coverage_definition":"Unicode source-span code points, excluding explicitly excluded spans and parser separators outside spans."}
    if not args.fixture_only:
        report["p06"] = verify_real()
    report["fixtures"] = verify_fixtures()
    destination = ROOT / ".local" / "m04-smoke.json"
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps({"status":report["status"],"mode":report["mode"],"p06_chunks":report.get("p06",{}).get("chunk_count"),
        "fixture_chunks":[item["chunk_count"] for item in report["fixtures"]["configurations"]],
        "fixture_workspace_deleted":report["fixtures"]["disposable_workspace_deleted"],"output":".local/m04-smoke.json"}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"M04 verification did not pass ({type(error).__name__}); raw source and configuration details suppressed.")
        sys.exit(1)
