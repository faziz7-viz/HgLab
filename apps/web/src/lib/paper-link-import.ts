import { safeSourceUrl, type ImportInput, type PaperLookup, type SourceMetadata } from "./ingestion.ts";

export type PaperLookupState={url:string;status:"idle"|"invalid"|"waiting"|"loading"|"ready"|"error";preview:PaperLookup|null;error:string};
export const emptyPaperLookup:PaperLookupState={url:"",status:"idle",preview:null,error:""};
type Lookup=(url:string,signal:AbortSignal)=>Promise<PaperLookup>;

// Own both the timer and request so a changed link invalidates results synchronously.
export function createPaperLinkLookup(lookup:Lookup,onChange:(state:PaperLookupState)=>void){
  let state=emptyPaperLookup,generation=0,disposed=false;
  let timer:ReturnType<typeof setTimeout>|undefined,request:AbortController|undefined;
  function cancel(){generation++;clearTimeout(timer);request?.abort();request=undefined;}
  function publish(next:PaperLookupState){state=next;if(!disposed)onChange(next);}
  async function run(){
    if(disposed)return;
    const current=generation,url=state.url.trim(),controller=new AbortController();request=controller;
    publish({...state,status:"loading",preview:null,error:""});
    try{
      const preview=await lookup(url,AbortSignal.any([controller.signal,AbortSignal.timeout(40000)]));
      if(!disposed&&current===generation&&!controller.signal.aborted)publish({...state,status:"ready",preview,error:""});
    }catch(error){
      if(!disposed&&current===generation&&!controller.signal.aborted)publish({...state,status:"error",preview:null,error:error instanceof Error?error.message:"Paper lookup could not be completed. Try again."});
    }
  }
  function updateUrl(url:string,immediate=false){
    if(disposed)return;
    cancel();
    const value=url.trim(),valid=value.length<=2000&&safeSourceUrl(value)!==null;
    publish({url,status:!value?"idle":valid?"waiting":"invalid",preview:null,error:""});
    if(valid){if(immediate)void run();else timer=setTimeout(()=>void run(),600);}
  }
  return {updateUrl,retry:()=>updateUrl(state.url,true),dispose:()=>{disposed=true;cancel();}};
}

export type CitationEdits=Partial<Pick<SourceMetadata,"title"|"authors"|"publication_year">>;
export function paperLinkImportInput(preview:PaperLookup,mode:"full_text"|"citation_only",edits:CitationEdits,publicConfirmed:boolean,rightsConfirmed:boolean,now=Date.now()):ImportInput{
  if(Date.parse(preview.expires_at)<=now)throw new Error("This paper preview has expired. Refresh the lookup before importing.");
  const metadata={...preview.metadata,...edits};
  if(mode==="citation_only")return {kind:"identifier",lookup_id:preview.lookup_id,metadata,rights:{...preview.rights,reuse_permitted:false}};
  if(preview.availability!=="full_text_candidate"||!safeSourceUrl(preview.source_url))throw new Error("This preview has no eligible full text. Save its citation or use manual intake with separate permission evidence.");
  if(!publicConfirmed||!rightsConfirmed)throw new Error("Confirm the public content and recorded reuse permission before importing full text.");
  return {kind:"url",lookup_id:preview.lookup_id,source_url:preview.source_url!,metadata,rights:{...preview.rights,reuse_permitted:true},public_confirmed:true};
}
