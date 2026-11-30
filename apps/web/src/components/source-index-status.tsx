import type {DocumentSummary} from "../lib/ingestion";

const indexLabels={not_started:"Indexing not started",sync_pending:"Index synchronization pending",indexed:"Indexed",failed:"Index preparation failed"};

export function SourceIndexStatus({source}:{source:Pick<DocumentSummary,"indexing_status"|"last_indexed_version_id">}){
  return <p className="small muted source-index-status">
    <strong>{indexLabels[source.indexing_status]}</strong> · Last indexed version {source.last_indexed_version_id?<code>{source.last_indexed_version_id}</code>:"not recorded"}
  </p>;
}
