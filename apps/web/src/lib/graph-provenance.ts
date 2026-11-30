import type {GraphEdge,GraphNode,GraphResult} from './graph-types';
import type {Assessment,SnapshotDetail,RegistryRecord} from './registry-types';
/** UUIDv5 (SHA-1) identity is the fixed server manifest format, not a trust signal. */
export function graphEdgeId(recordId:string,type:string){
 const bytes=[...recordId.replaceAll('-','').match(/../g)!.map(x=>parseInt(x,16)),...new TextEncoder().encode(type)],bits=bytes.length*8;bytes.push(128);while(bytes.length%64!==56)bytes.push(0);for(let i=7;i>=0;i--)bytes.push(i<4?bits>>>i*8&255:0);
 const h=[0x67452301,0xefcdab89,0x98badcfe,0x10325476,0xc3d2e1f0],rot=(x:number,n:number)=>x<<n|x>>>(32-n);
 for(let at=0;at<bytes.length;at+=64){const w:number[]=[];for(let i=0;i<16;i++)w[i]=(bytes[at+i*4]<<24|bytes[at+i*4+1]<<16|bytes[at+i*4+2]<<8|bytes[at+i*4+3])|0;for(let i=16;i<80;i++)w[i]=rot(w[i-3]^w[i-8]^w[i-14]^w[i-16],1);let [a,b,c,d,e]=h;for(let i=0;i<80;i++){const f=i<20?(b&c|~b&d):i<40?b^c^d:i<60?b&c|b&d|c&d:b^c^d,k=i<20?0x5a827999:i<40?0x6ed9eba1:i<60?0x8f1bbcdc:0xca62c1d6,t=(rot(a,5)+f+e+k+w[i])|0;e=d;d=c;c=rot(b,30);b=a;a=t;}for(const [i,v] of [a,b,c,d,e].entries())h[i]=(h[i]+v)|0;}
 const hash=h.map(x=>(x>>>0).toString(16).padStart(8,'0')).join('').slice(0,32).split('');hash[12]='5';hash[16]=((parseInt(hash[16],16)&3)|8).toString(16);const s=hash.join('');return `${s.slice(0,8)}-${s.slice(8,12)}-${s.slice(12,16)}-${s.slice(16,20)}-${s.slice(20)}`;
}
export function graphNodeLabel(r:RegistryRecord,d:SnapshotDetail){if(r.type==='study'||r.type==='analysis')return r.data.label;if(r.type==='cohort')return r.data.canonical_name;if(r.type==='cohort_use'){const a=d.records.find(v=>v.id===r.data.analysis_id);return r.data.subset_label||`Cohort use — ${a?.type==='analysis'?a.data.label:'Analysis'}`;}return '';}
/** Rebuild the bounded scientific ID topology from pinned PG records for response checks. */
export function graphManifest(a:Assessment,d:SnapshotDetail,isEligible:(r:RegistryRecord)=>boolean){
 const records=new Map(d.records.filter(isEligible).map(r=>[r.id,r])),nodes=new Map<string,{id:string;type:GraphNode['type'];record_revision_id:string|null}>(),edges:GraphEdge[]=[];
 const node=(id:string,type:GraphNode['type'],revision:string|null)=>nodes.set(id,{id,type,record_revision_id:revision});
 for(const r of records.values())if(r.type==='document_study'&&a.document_ids.includes(r.data.document_id)){const s=records.get(r.data.study_id);if(s?.type==='study'){node(r.data.document_id,'Document',null);node(s.id,'Study',s.revision_id);}}
 for(const r of records.values())if(r.type==='analysis'&&nodes.get(r.data.study_id)?.type==='Study')node(r.id,'Analysis',r.revision_id);
 for(const r of records.values())if(r.type==='cohort_use'&&nodes.get(r.data.analysis_id)?.type==='Analysis'){const c=records.get(r.data.cohort_id);if(c?.type==='cohort'){node(c.id,'Cohort',c.revision_id);node(r.id,'CohortUse',r.revision_id);}}
 const edge=(r:RegistryRecord,type:GraphEdge['type'],source:string,target:string,relation:GraphEdge['relation']=null)=>{if(nodes.has(source)&&nodes.has(target))edges.push({id:graphEdgeId(r.id,type),type,source,target,record_id:r.id,record_revision_id:r.revision_id,source_assertion_ids:[...r.source_assertion_ids].sort(),relation});};
 for(const r of records.values()){if(r.type==='document_study')edge(r,'REPORTS',r.data.document_id,r.data.study_id);if(r.type==='analysis')edge(r,'HAS_ANALYSIS',r.data.study_id,r.id);if(r.type==='cohort_use'){edge(r,'USES',r.data.analysis_id,r.id);edge(r,'FROM_RESOURCE',r.id,r.data.cohort_id);}if(r.type==='overlap_assertion')edge(r,'OVERLAP_ASSERTION',r.data.left_cohort_use_id,r.data.right_cohort_use_id,r.data.relation);if(r.type==='meta_membership')edge(r,'INCLUDES_ANALYSIS',r.data.parent_analysis_id,r.data.member_analysis_id);}
 return {nodes,edges};
}
export function boundedGraphTopology(x:GraphResult,manifest:ReturnType<typeof graphManifest>){
 const nodes=new Set(x.root_ids),edges=new Set<string>();
 if(x.template==='shared_resource'){const uses=manifest.edges.filter(e=>e.type==='FROM_RESOURCE'&&e.target===x.root_ids[0]);for(const e of uses){nodes.add(e.source);edges.add(e.id);for(const u of manifest.edges.filter(v=>v.type==='USES'&&v.target===e.source)){nodes.add(u.source);edges.add(u.id);}}}
 if(x.template==='meta_membership'){let frontier=[x.root_ids[0]];for(let hop=0;hop<2;hop++){const next:string[]=[];for(const e of manifest.edges.filter(e=>e.type==='INCLUDES_ANALYSIS'&&frontier.includes(e.source))){nodes.add(e.target);edges.add(e.id);next.push(e.target);}frontier=next;}}
 if(x.template==='overlap'){const [left,right]=x.root_ids,relations=manifest.edges.filter(e=>e.type==='OVERLAP_ASSERTION');const neighbor=(e:GraphEdge,n:string)=>e.source===n?e.target:e.target===n?e.source:null;for(const e of relations){const middle=neighbor(e,left);if(!middle)continue;if(middle===right){edges.add(e.id);continue;}for(const other of relations)if(other.id!==e.id&&neighbor(other,middle)===right){nodes.add(middle);edges.add(e.id);edges.add(other.id);}}}
 return {nodes,edges};
}
