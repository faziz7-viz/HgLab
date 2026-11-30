import type {GraphEvent,GraphResult} from './graph-types';
export function graphMeaning(result:GraphResult){if(result.state!=='ready'||result.truncated)return 'Overlap not fully assessed';return result.edges.length?'Documented relationships are shown for this saved basis.':'No documented relationship in this bounded query; overlap is unknown.';}

/** Exhausted processing permits only the server's lock-protected recovery probe. */
export function canReconcileProjection(event:Pick<GraphEvent,'status'|'attempt'|'max_attempts'>|null|undefined,loading:boolean){return !loading&&(!event||event.attempt<event.max_attempts||event.status==='processing');}
