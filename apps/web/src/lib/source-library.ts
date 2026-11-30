import {apiJson, type DocumentState, type DocumentSummary, type Page, type ReviewedMetadata, type SourceMetadata} from "./ingestion.ts";

export const libraryPopulations=["human","nonhuman","unknown"] as const;
export type LibraryFilters={
  q:string;
  status:DocumentState|"";
  publication_year:string;
  source_type:SourceMetadata["source_type"]|"";
  human_status:NonNullable<ReviewedMetadata["human_status"]>|"unknown"|"";
};
type LibraryState={filters:LibraryFilters;items:DocumentSummary[];cursor:string|null;loading:boolean;error:string};
export const emptyLibraryState=():LibraryState=>({filters:{q:"",status:"",publication_year:"",source_type:"",human_status:""},items:[],cursor:null,loading:true,error:""});

export function validLibraryYear(year:string){return /^\d{4}$/.test(year)&&+year>=1600&&+year<=2200;}
export function filteredLibrary(filters:LibraryFilters){return Object.values(filters).some(value=>value.trim()!=="");}
export function matchesLibraryMetadata(document:DocumentSummary,filters:Omit<LibraryFilters,"q">){
  return (!filters.status||filters.status===document.state)
    &&(!filters.publication_year||+filters.publication_year===document.metadata.publication_year)
    &&(!filters.source_type||filters.source_type===document.metadata.source_type)
    &&(!filters.human_status||filters.human_status===(document.metadata.human_status??"unknown"));
}
function libraryPath(filters:LibraryFilters,cursor:string|null){
  const params=new URLSearchParams({limit:"20"});
  for(const [key,value] of Object.entries(filters))if(value.trim())params.set(key,value.trim());
  if(cursor)params.set("cursor",cursor);
  return `/api/documents?${params}`;
}

export function createSourceLibrary({onChange,request=apiJson<Page<DocumentSummary>>,delay=200}:{
  onChange:(state:LibraryState)=>void;request?:(path:string,init:RequestInit)=>Promise<Page<DocumentSummary>>;delay?:number;
}){
  let state=emptyLibraryState(),active=true;
  let pending:AbortController|null=null,timer:ReturnType<typeof setTimeout>|undefined;
  function publish(patch:Partial<LibraryState>){if(active){state={...state,...patch};onChange(state);}}
  function cancel(){clearTimeout(timer);pending?.abort();pending=null;}
  async function load(cursor:string|null=null){
    const operation=new AbortController();
    pending=operation;
    const current=()=>active&&pending===operation&&!operation.signal.aborted;
    publish({loading:true,error:""});
    try{
      const page=await request(libraryPath(state.filters,cursor),{signal:AbortSignal.any([operation.signal,AbortSignal.timeout(15000)])});
      if(!current())return;
      if(cursor&&page.next_cursor===cursor)throw Error("The Library returned the same page cursor. Refresh saved documents.");
      const items=cursor?[...state.items,...page.items.filter(item=>!state.items.some(existing=>existing.id===item.id))]:page.items;
      publish({items,cursor:page.next_cursor});
    }catch(error){if(current())publish({error:error instanceof Error?error.message:"Could not load saved documents."});}
    finally{if(current()){pending=null;publish({loading:false});}}
  }
  function refresh(clear=false){
    cancel();
    const {publication_year}=state.filters;
    if(publication_year&&!validLibraryYear(publication_year)){
      publish({items:[],cursor:null,loading:false,error:"Enter a whole publication year from 1600 through 2200."});return;
    }
    publish({loading:true,error:"",...(clear?{items:[],cursor:null}:{})});
    if(delay)timer=setTimeout(()=>{void load();},delay);
    else void load();
  }
  return {
    setFilters(patch:Partial<LibraryFilters>){
      publish({filters:{...state.filters,...patch}});refresh(true);
    },
    refresh:()=>refresh(),
    async more(){if(state.cursor&&!state.loading)await load(state.cursor);},
    updateDocument(updated:DocumentSummary){
      if(state.filters.q.trim()||!matchesLibraryMetadata(updated,state.filters)||!state.items.some(item=>item.id===updated.id)){
        refresh(true);return;
      }
      cancel();
      publish({items:state.items.map(item=>item.id===updated.id?updated:item),loading:false,error:""});
    },
    dispose(){active=false;cancel();},
  };
}
