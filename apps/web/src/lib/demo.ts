// Synthetic UI fixtures only. Never use these records as research evidence.
export const DEMO_LABEL = "Illustrative — not research evidence";
export type DemoSource = {id:string;title:string;type:string;coverage:string;version:string;section:string;passage:string;kind:"illustrative"};
export const demoSources: readonly DemoSource[] = [
  {id:"demo-doc-01",title:"Example document A · Human genetics",type:"Genetic association",coverage:"Full-text example",version:"demo-v1",section:"Results placeholder",passage:"This is a teaching passage, not a quotation from a paper. A real passage would report a genetic association, the phenotype studied, and its uncertainty. No association or effect is asserted here.",kind:"illustrative"},
  {id:"demo-doc-02",title:"Example document B · Population context",type:"Population study",coverage:"Full-text example",version:"demo-v1",section:"Methods placeholder",passage:"This is a teaching passage, not a quotation from a paper. A real methods passage would identify the population and study design. Population size, ancestry, and cohort overlap have not been assessed here.",kind:"illustrative"},
  {id:"demo-doc-03",title:"Example document C · Evidence limits",type:"Abstract example",coverage:"Abstract-only example",version:"demo-v1",section:"Abstract placeholder",passage:"This is a teaching passage, not a quotation from a paper. An abstract can leave methods and uncertainty unresolved. This example demonstrates a coverage limitation; it contains no scientific finding.",kind:"illustrative"},
];
export const demoEvidence = [
  {id:"demo-evidence-01",sourceId:"demo-doc-01",title:"A finding needs a supporting passage",summary:"Placeholder for a human genetic finding. No direction, effect size, or confidence interval has been extracted.",limitation:"Effect and uncertainty: not extracted",kind:"illustrative"},
  {id:"demo-evidence-02",sourceId:"demo-doc-02",title:"Population context needs review",summary:"Placeholder for study design and population details. A second document does not establish independent replication.",limitation:"Cohort overlap: not assessed",kind:"illustrative"},
  {id:"demo-evidence-03",sourceId:"demo-doc-03",title:"Source coverage limits the answer",summary:"Placeholder for an abstract-only limitation. A real review would keep missing methods and full-text coverage visible.",limitation:"Full text: unavailable in this example",kind:"illustrative"},
] as const;
export type DemoBrief = {kind:"illustrative";status:"draft";exportAllowed:false;question:string;gene:string;disease:string;sourceIds:string[];evidenceIds:string[];narrative:string};
export type DemoState = {selectedIds:string[];question:string;gene:string;disease:string;reviewed:boolean;includedIds:string[];brief:DemoBrief|null};
export type DemoAction = {type:"scope";field:"question"|"gene"|"disease";value:string}|{type:"toggle_source";id:string}|{type:"select_sources";ids:readonly string[]}|{type:"toggle_evidence";id:string}|{type:"review"}|{type:"create_brief"}|{type:"edit_brief";value:string}|{type:"reset"};
export const initialDemoState: DemoState = {selectedIds:demoSources.map(source=>source.id),question:"What evidence in my selected papers links HSD17B13 to metabolic liver disease?",gene:"HSD17B13",disease:"metabolic liver disease",reviewed:false,includedIds:[],brief:null};

export function reviewBlockReason(state:DemoState):string|null {
  if (!state.selectedIds.length) return "Select at least one example document in Library.";
  if (!state.question.trim()) return "Write a question before previewing evidence.";
  if (!state.gene.trim() || !state.disease.trim()) return "Enter a gene and a disease or phenotype for the scope.";
  return null;
}
export function includedEvidence(state:DemoState) {
  return state.reviewed ? demoEvidence.filter(item=>state.selectedIds.includes(item.sourceId)&&state.includedIds.includes(item.id)) : [];
}
function invalidate(state:DemoState):DemoState { return {...state,reviewed:false,includedIds:[],brief:null}; }

export function demoReducer(state:DemoState,action:DemoAction):DemoState {
  switch (action.type) {
    case "scope": return state[action.field]===action.value ? state : invalidate({...state,[action.field]:action.value});
    case "toggle_source": {
      if (!demoSources.some(source=>source.id===action.id)) return state;
      return invalidate({...state,selectedIds:state.selectedIds.includes(action.id)?state.selectedIds.filter(id=>id!==action.id):[...state.selectedIds,action.id]});
    }
    case "select_sources": return invalidate({...state,selectedIds:[...new Set(action.ids)].filter(id=>demoSources.some(source=>source.id===id))});
    case "review": return reviewBlockReason(state) ? state : {...state,reviewed:true,includedIds:demoEvidence.filter(item=>state.selectedIds.includes(item.sourceId)).map(item=>item.id),brief:null};
    case "toggle_evidence": {
      if (!state.reviewed || !demoEvidence.some(item=>item.id===action.id&&state.selectedIds.includes(item.sourceId))) return state;
      return {...state,includedIds:state.includedIds.includes(action.id)?state.includedIds.filter(id=>id!==action.id):[...state.includedIds,action.id],brief:null};
    }
    case "create_brief": {
      const evidence=includedEvidence(state);
      if (!evidence.length) return state;
      return {...state,brief:{kind:"illustrative",status:"draft",exportAllowed:false,question:state.question,gene:state.gene,disease:state.disease,sourceIds:[...state.selectedIds],evidenceIds:evidence.map(item=>item.id),narrative:"This example shows where a source-grounded answer will appear. No scientific conclusion has been generated. Review the example passages and limitations to learn how a future brief will be assembled."}};
    }
    case "edit_brief": return state.brief ? {...state,brief:{...state.brief,narrative:action.value,status:"draft"}} : state;
    case "reset": return {...initialDemoState,selectedIds:[...initialDemoState.selectedIds],includedIds:[]};
  }
}
