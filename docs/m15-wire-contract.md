# M15 public wire contract

POST /api/v1/runs keeps the M11 question, corpus_snapshot_id and filters. Paper-only requests use include_open_targets=false, profile_id="papers-m11-v1" and absent or null external_scope. Enriched requests use true, "papers-opentargets-m15-v1" and external_scope. The closed input scope contains target_label, phenotype_label and optional nullable selected_target_id and selected_phenotype_id. The server uses the existing M14 label/identifier rules. Invalid combinations return INVALID_REQUEST.

Run status, run evidence and Brief views each add a top-level external_context. Paper-only HTTP responses omit this field, including wrapped run and Brief mutations, preserving the original closed wire shape. Enriched pending or withdrawn context is null. Enriched runs have 18 progress stages including query_open_targets after validate_scope. Paper runs retain 17. Manifest JSON has a top-level external_context only for enriched exports. Brief configuration profile_id supports both IDs. Existing paper counts and eight section IDs are unchanged.

The following TypeScript describes the closed wire shapes. All keys are required unless marked optional. Timestamps are ISO 8601 with a UTC offset. All hashes are SHA-256 hex. Provider fields with unavailable values retain null.

```ts
type Scope = {target_label:string,phenotype_label:string,selected_target_id?:string|null,selected_phenotype_id?:string|null}
type FieldCitation = {field:string,pointer:string,exchange_index:number,raw_sha256:string,value_sha256:string}
type Entity = {id:string,label:string|null,provenance:FieldCitation[]}
type Selected = Entity & {selection:"explicit_operator"|"unique_exact_label"}
type Publication = {identifier:string|null,status:"matched"|"ambiguous"|"unmatched"|"missing"|"unsupported",document_id:string|null,metadata_revision_id:string|null,study_ids:string[]}
type ExternalRecord = {id:string,datasource_id:string,datatype_id:string,score:number,target_id:string,phenotype_id:string,literature:string[]|null,provenance:FieldCitation[],publications:Publication[]}
type ExternalContext = {
 schema_version:"m15-external-v1",id:string,run_id:string,workspace_id:string,
 source:"Open Targets",request:Scope,target:Selected|null,phenotype:Selected|null,
 candidates:{targets:Entity[],diseases:Entity[]},
 status:"complete"|"empty"|"partial"|"needs_review"|"schema_changed"|"auth_required"|"unavailable",
 complete:boolean,error_code:string|null,retrieved_at:string|null,
 release:{year:string,month:string,iteration:string|null}|null,release_provenance:FieldCitation|null,
 contract_sha256:string,raw_sha256:string[],payload_sha256:string,
 pages:number,reported_total:number|null,returned:number,excluded_by_filters:number,
 records:ExternalRecord[],cost_status:"unknown"
}
```

Record counts refer to the external query. returned counts all retrieved records, records contains only filter-eligible rows, excluded_by_filters counts the difference. complete describes provider pagination, independently of filtering. Each publication match requires one exact PMID in the frozen corpus metadata. An ambiguous identifier provides no document selection. Missing study IDs, year, human status, effect direction, ancestry and full-text coverage are unknown. The narrower diagnostic phenotype is “non-alcoholic fatty liver”. A broader question about liver disease does not establish that scope.

payload_sha256 uses SHA-256 over canonical UTF-8 JSON of every field except payload_sha256. The server sorts keys, uses compact separators, preserves Unicode and uses the M14 JSON number encoder. contract_sha256 is the SHA-256 of the exact bytes of the installed contract.v1.json. Each field citation identifies the 1-based private exchange ordinal, the response-byte hash and the canonical field-value hash. Browser clients use the saved server projection. Run status, cancel and resume accept a maximum one-megabyte response. Private transcripts are replayable inside the workspace's PostgreSQL database and never have a public download route.

The Brief basis includes external_context_sha256 for the enriched profile. Paper-only manifests retain their original serialization. The method_provenance section appends the heading “Open Targets database context” and literal paragraphs. A browser that displays the structured context in a separate panel can render that panel in place of the appended paragraphs.

The closed context is bounded to 500,000 compact UTF-8 bytes. Across one record's publication links there may be at most 200 study IDs in total. The pinned registry contains at most 200 record revisions including the document-to-study links themselves. A single record has distinct literature IDs, and one frozen document carries one PMID. Saved evidence and Brief/export responses have a 3,000,000-byte limit to retain the legacy paper envelope plus the external projection.


The parent gives acquisition and publication a single monotonic deadline, capped at 20 seconds and ending at least 60 seconds before the paper deadline. The final five seconds are reserved for local replay and publication. Admission persists a hash-bound unavailable fallback. If the deadline expires, the checkpoint hands off the pre-bound ID without another database wait. Both phases check source and ownership state, use deadline-bounded DB operations and are externally killable. An invalid receipt suffix yields REPLAY_INVALID and only independently replayable earlier facts. Source dependency records include any outside snapshot used to prove registry study links.
