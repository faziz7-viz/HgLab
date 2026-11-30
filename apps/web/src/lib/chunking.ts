import type { DocumentSummary, Page, Span, Version } from "./ingestion";

export type ChunkConfig = {
  max_tokens: number; overlap_tokens: number; tokenizer: "cl100k_base"; tokenizer_version: "0.14.0";
  splitter_version: "m04-recursive-v1"; boundary_policy: "paragraph-sentence-word-character-v1";
  context_policy: "title-section-v1"; table_policy: "header-row-groups-v1";
};
export type SpanMapping = {source_span_id:string;chunk_start:number;chunk_end:number;source_start:number;source_end:number;role:"body"|"overlap"|"table_header"|"table_row"};
export type GeneratedRange = {chunk_start:number;chunk_end:number;kind:"separator"};
export type ExcludedSpan = {source_span_id:string;section_path:string[];table_id:string|null;reason:string};
export type ChunkListItem = {id:string;ordinal:number;kind:"text"|"table"|"caption";section_path:string[];table_id:string|null;token_count:number;overlap_token_count:number;repeated_header_token_count:number;quantitative_extraction_eligible:boolean;warnings:string[]};
export type Chunk = ChunkListItem & {
  workspace_id:string;document_id:string;document_version_id:string;chunk_set_id:string;text:string;
  text_hash:string;embedding_input_hash:string;config_hash:string;parser_version:string;splitter_version:string;
  embedding_input:string;embedding_input_token_count:number;span_mappings:SpanMapping[];generated_ranges:GeneratedRange[];
};
export type ChunkSet = {
  id:string;workspace_id:string;document_id:string;document_version_id:string;parsed_artifact_hash:string;config:ChunkConfig;
  config_hash:string;parser_version:string;created_at:string;chunk_count:number;total_text_tokens:number;
  total_embedding_input_tokens:number;total_overlap_tokens:number;exclusions:ExcludedSpan[];warnings:string[];
  coverage:"full_text"|"abstract_only";indexing_status:"not_started";
};
export type SourceExcerpt = {source_span_id:string;source_start:number;source_end:number;artifact_start:number;artifact_end:number;text:string;context_text:string;context_start:number;source_length:number;kind:Span["kind"];paragraph_id:string|null;page_label:string|null;table_id:string|null;section_path:string[]};
export type ChunkDetail = {chunk:Chunk;source_excerpts:SourceExcerpt[]};
export type ChunkSetPage = Page<ChunkSet>;
export type ChunkPage = Page<ChunkListItem>;
export type BuildChunkSetResponse = {chunk_set:ChunkSet;reused:boolean};
export type ChunkSegment = {text:string;role:SpanMapping["role"]|"separator";quoteable:boolean;start:number;end:number};

export function buildChunkPayload(versionId:string,maxTokens:string,overlapTokens:string) {
  if(!/^\d+$/.test(maxTokens)||!/^\d+$/.test(overlapTokens))throw new Error("Enter whole numbers for the maximum and overlap.");
  const max=Number(maxTokens),overlap=Number(overlapTokens);
  if(max<100||max>1000)throw new Error("Maximum tokens must be from 100 to 1,000.");
  if(overlap<0||overlap>200||overlap>=max)throw new Error("Overlap must be from 0 to 200 and smaller than the maximum.");
  return {version_id:versionId,config:{max_tokens:max,overlap_tokens:overlap}};
}

export function chunkEligibility(document:DocumentSummary,version:Version):string|null {
  if(document.state==="quarantined"||version.parse_status==="quarantined")return "This source is quarantined. Chunk preview is unavailable.";
  if(version.access_level==="metadata_only")return "This version contains citation metadata only. Parsed full text or an abstract is needed for chunk preview.";
  if(version.rights_status!=="recorded"||version.metadata_provenance.rights?.status==="review_required"||!version.rights.reuse_permitted)return "Rights need review before this version can be chunked.";
  const affected=["correction_notice","retraction_notice","expression_of_concern"];
  if(affected.includes(version.metadata.publication_status)||affected.includes(document.metadata.publication_status))return "A publication notice is recorded. This source needs review before chunk preview is available.";
  if(document.state==="failed"||version.parse_status!=="parsed"||!version.parsed_artifact_hash)return "This version does not have eligible parsed text. Review its import status and extraction warnings.";
  return null;
}

function validRange(start:number,end:number,length:number) {return Number.isSafeInteger(start)&&Number.isSafeInteger(end)&&start>=0&&end>start&&end<=length;}

export function highlightSourceExcerpt(excerpt:SourceExcerpt) {
  const points=Array.from(excerpt.context_text),start=excerpt.source_start-excerpt.context_start,end=excerpt.source_end-excerpt.context_start;
  if(!validRange(start,end,points.length)||excerpt.context_start<0||excerpt.source_end>excerpt.source_length||points.slice(start,end).join("")!==excerpt.text)throw new Error("The source excerpt does not match its recorded character offsets.");
  return {before:points.slice(0,start).join(""),highlight:points.slice(start,end).join(""),after:points.slice(end).join("")};
}

/** Every displayed character belongs to an exact source range or an explicit generated separator. */
export function chunkSegments(detail:ChunkDetail):ChunkSegment[] {
  const {chunk,source_excerpts:excerpts}=detail,points=Array.from(chunk.text);
  if(chunk.span_mappings.length!==excerpts.length)throw new Error("The chunk is missing source mappings.");
  const segments:ChunkSegment[]=chunk.span_mappings.map((mapping,index)=>{
    const excerpt=excerpts[index],text=points.slice(mapping.chunk_start,mapping.chunk_end).join("");
    if(!validRange(mapping.chunk_start,mapping.chunk_end,points.length)||mapping.source_span_id!==excerpt.source_span_id||mapping.source_start!==excerpt.source_start||mapping.source_end!==excerpt.source_end||mapping.chunk_end-mapping.chunk_start!==mapping.source_end-mapping.source_start||text!==excerpt.text||excerpt.artifact_end-excerpt.artifact_start!==mapping.source_end-mapping.source_start)throw new Error("The chunk does not match its source mapping.");
    highlightSourceExcerpt(excerpt);
    return {text,role:mapping.role,quoteable:true,start:mapping.chunk_start,end:mapping.chunk_end};
  });
  for(const range of chunk.generated_ranges){
    const text=points.slice(range.chunk_start,range.chunk_end).join("");
    if(!validRange(range.chunk_start,range.chunk_end,points.length)||range.kind!=="separator"||!/^\s+$/.test(text))throw new Error("The chunk has an invalid generated range.");
    segments.push({text,role:"separator",quoteable:false,start:range.chunk_start,end:range.chunk_end});
  }
  segments.sort((a,b)=>a.start-b.start);
  let offset=0;for(const segment of segments){if(segment.start!==offset)throw new Error("The chunk ranges do not cover its text exactly.");offset=segment.end;}
  if(offset!==points.length)throw new Error("The chunk ranges do not cover its text exactly.");
  return segments;
}

export const CHUNK_PAGE_SIZE=20;
export function chunkPageForOrdinal(ordinal:number,count:number):number {
  const bounded=Math.min(Math.max(0,Math.floor(ordinal)),Math.max(0,count-1));
  return Math.floor(bounded/CHUNK_PAGE_SIZE)*CHUNK_PAGE_SIZE;
}

export type ChunkPreviewState = {
  sets:ChunkSet[];selectedSetId:string;chunks:ChunkListItem[];pageCursor:number;nextCursor:string|null;
  selectedChunkId:string;detail:ChunkDetail|null;loadingSets:boolean;loadingPage:boolean;loadingDetail:boolean;building:boolean;
  setsError:string;pageError:string;detailError:string;buildError:string;notice:string;
};
export function emptyChunkPreview():ChunkPreviewState {return {sets:[],selectedSetId:"",chunks:[],pageCursor:0,nextCursor:null,selectedChunkId:"",detail:null,loadingSets:false,loadingPage:false,loadingDetail:false,building:false,setsError:"",pageError:"",detailError:"",buildError:"",notice:""};}
type RequestSlot="sets"|"build"|"page"|"detail";
type ChunkRequest=(path:string,init?:RequestInit)=>Promise<unknown>;

/** Owns request lifetimes for one immutable source version, including transports that ignore abort. */
export function createChunkPreview({documentId,versionId,request,onChange}:{documentId:string;versionId:string;request:ChunkRequest;onChange:(state:ChunkPreviewState)=>void}) {
  let state=emptyChunkPreview(),active=true;
  const pending=new Map<RequestSlot,AbortController>();
  function publish(patch:Partial<ChunkPreviewState>){if(active){state={...state,...patch};onChange(state);}}
  function cancel(...slots:RequestSlot[]){for(const slot of slots){pending.get(slot)?.abort();pending.delete(slot);}}
  function start(slot:RequestSlot){cancel(slot);const controller=new AbortController();pending.set(slot,controller);return {signal:AbortSignal.any([controller.signal,AbortSignal.timeout(slot==="build"?40000:30000)]),current:()=>active&&pending.get(slot)===controller&&!controller.signal.aborted};}
  function errorMessage(cause:unknown){return cause instanceof Error?(cause.name==="TimeoutError"?"The request timed out. Try again.":cause.message):"Chunk preview could not be loaded. Try again.";}
  function requireSet(set:ChunkSet){if(set.document_id!==documentId||set.document_version_id!==versionId)throw new Error("The saved set belongs to a different source version.");}

  async function selectChunk(id:string){
    if(!active||!state.chunks.some(chunk=>chunk.id===id))return;
    const selectedSetId=state.selectedSetId,operation=start("detail");
    publish({selectedChunkId:id,detail:null,loadingDetail:true,detailError:""});
    try {
      const data=await request(`/api/chunks/${id}`,{signal:operation.signal}) as ChunkDetail;
      if(!operation.current())return;
      if(data.chunk.id!==id||data.chunk.chunk_set_id!==selectedSetId||data.chunk.document_id!==documentId||data.chunk.document_version_id!==versionId)throw new Error("The chunk belongs to a different source selection.");
      chunkSegments(data);publish({detail:data});
    }catch(cause){if(operation.current())publish({detailError:errorMessage(cause)});}
    finally{if(operation.current())publish({loadingDetail:false});}
  }

  async function goToOrdinal(ordinal:number,force=false){
    const set=state.sets.find(item=>item.id===state.selectedSetId);if(!active||!set)return;
    const cursor=chunkPageForOrdinal(ordinal,set.chunk_count),target=Math.min(Math.max(0,Math.floor(ordinal)),Math.max(0,set.chunk_count-1));
    const existing=state.chunks.find(chunk=>chunk.ordinal===target);
    if(!force&&cursor===state.pageCursor&&existing){void selectChunk(existing.id);return;}
    cancel("detail");const operation=start("page");
    publish({chunks:[],pageCursor:cursor,nextCursor:null,selectedChunkId:"",detail:null,loadingPage:true,loadingDetail:false,pageError:"",detailError:""});
    try {
      const page=await request(`/api/chunk-sets/${set.id}/chunks?cursor=${cursor}&limit=${CHUNK_PAGE_SIZE}`,{signal:operation.signal}) as ChunkPage;
      if(!operation.current())return;
      publish({chunks:page.items,nextCursor:page.next_cursor});
      const selected=page.items.find(chunk=>chunk.ordinal===target)??page.items[0];if(selected)void selectChunk(selected.id);
    }catch(cause){if(operation.current())publish({pageError:errorMessage(cause)});}
    finally{if(operation.current())publish({loadingPage:false});}
  }

  function selectSet(id:string){
    if(!active||!state.sets.some(set=>set.id===id))return;
    cancel("sets","build","page","detail");
    publish({selectedSetId:id,chunks:[],pageCursor:0,nextCursor:null,selectedChunkId:"",detail:null,building:false,loadingSets:false,loadingPage:false,loadingDetail:false,pageError:"",detailError:"",buildError:""});
    void goToOrdinal(0);
  }

  async function loadSets(){
    if(!active)return;const operation=start("sets");publish({loadingSets:true,setsError:""});
    try {
      const page=await request(`/api/documents/${documentId}/chunk-sets?version_id=${versionId}`,{signal:operation.signal}) as ChunkSetPage;
      if(!operation.current())return;
      page.items.forEach(requireSet);publish({sets:page.items});
      const id=page.items.some(set=>set.id===state.selectedSetId)?state.selectedSetId:page.items[0]?.id;
      if(id)selectSet(id);
    }catch(cause){if(operation.current())publish({setsError:errorMessage(cause)});}
    finally{if(operation.current())publish({loadingSets:false});}
  }

  async function build(maxTokens:string,overlapTokens:string){
    if(!active||state.building)return;
    let payload;try{payload=buildChunkPayload(versionId,maxTokens,overlapTokens);}catch(cause){publish({buildError:errorMessage(cause)});return;}
    cancel("sets");const operation=start("build");publish({building:true,loadingSets:false,buildError:"",notice:""});
    try {
      const data=await request(`/api/documents/${documentId}/chunk-sets`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload),signal:operation.signal}) as BuildChunkSetResponse;
      if(!operation.current())return;requireSet(data.chunk_set);
      publish({sets:[data.chunk_set,...state.sets.filter(set=>set.id!==data.chunk_set.id)].slice(0,100),notice:data.reused?"Loaded the existing immutable set for these settings.":"Saved a new immutable chunk set. Earlier configurations are preserved."});
      selectSet(data.chunk_set.id);
    }catch(cause){if(operation.current())publish({buildError:errorMessage(cause)});}
    finally{if(operation.current())publish({building:false});}
  }

  return {loadSets,build,selectSet,selectChunk,goToOrdinal,dispose(){active=false;cancel("sets","build","page","detail");}};
}
