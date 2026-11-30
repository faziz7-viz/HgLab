import type {HybridSnapshot} from './hybrid';
import type {Snapshot} from './retrieval';

/** Do not send an old question after an asynchronous whole-Library check. */
export async function withCurrentCorpus({token,currentToken,revalidate,adopt,action}:{
 token:string;currentToken:()=>string;
 revalidate:()=>Promise<{snapshot:HybridSnapshot;parent:Snapshot}|null>;
 adopt:(snapshot:HybridSnapshot,parent:Snapshot)=>boolean;
 action:(snapshot:HybridSnapshot)=>Promise<unknown>;
}){
 const ready=await revalidate();
 if(!ready||token!==currentToken()||!adopt(ready.snapshot,ready.parent))return false;
 await action(ready.snapshot);
 return true;
}
