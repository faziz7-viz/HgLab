import type {RunView} from './run-types';
import {reviewedAnnotationFields} from './ingestion.ts';
import type {FilterSpec,Parameters} from './hybrid';
export function isStandardReviewParameters(p:Parameters){return p.dense_top_k===40&&p.lexical_top_k===40&&p.fused_top_k===80&&p.rrf_k===60;}
export function canResumeRun(r:RunView,now=Date.now()){return r.status==='interrupted'&&r.resume_allowed&&r.resume_count<2&&r.remaining_ms>0&&!r.usage.uncertain&&r.usage.uncertain_usd===0&&r.deadline_at!==null&&Date.parse(r.deadline_at)>now;}
export function runPresentation(r:RunView){
 const states={
  queued:{title:'Review queued',description:'The saved review is waiting for a worker. No execution time has started.'},
  running:{title:'Review in progress',description:'Checking the frozen sources and evidence. Scientific claims appear only after final verification.'},
  interrupted:{title:'Review interrupted',description:r.resume_allowed?'Completed work is saved. You may explicitly resume within the original deadline.':'Completed work is saved. This run cannot currently resume safely.'},
  completed:{title:'Evidence review completed',description:r.answer_status==='partial'?'A partial answer passed machine checks. Unresolved questions and conflicts remain visible.':'The published draft passed machine checks. Expert review is required.'},
  insufficient:{title:'Insufficient research evidence',description:'No supported claim could be established from this scope. This is a research outcome; it does not establish absence of an association.'},
  degraded:{title:'Review completed with operational limits',description:'Supported or partial evidence is available with retrieval fallback or graph limitations. Inspect the warnings and original basis.'},
  failed:{title:'Review stopped safely',description:r.error?.code==='PROVIDER_OUTCOME_UNKNOWN'?'A provider outcome is uncertain. Its retained cost reservation is visible; the request cannot be repeated or resumed.':r.error?.code==='RUN_DEADLINE_EXCEEDED'?'The original execution deadline expired. This run cannot resume.':'An operational failure prevented publication of a verified answer. Inspect the saved error and usage.'},
  cancelled:{title:'Review cancelled',description:'Cancellation prevents later work. An already accepted provider request may finish and incur cost; no completed scientific answer is implied.'},
 };
 return states[r.status];
}
export function runScopeText(f:FilterSpec){const parts:string[]=[];
 if(f.year_min!==null||f.year_max!==null)parts.push(`Years ${f.year_min??'any'}–${f.year_max??'any'}`);
 if(f.source_types.length)parts.push(f.source_types.map(s=>s.replaceAll('_',' ')).join(', '));
 if(f.full_text_only)parts.push('Full text only');if(f.human_status)parts.push(`Reviewed population: ${f.human_status}`);
 for(const [key,label] of reviewedAnnotationFields){
  const values=f[key];if(values?.length)parts.push(`${label}: ${values.map(value=>JSON.stringify(value)).join(', ')}`);
 }
 if(f.include_unknown)parts.push('Unknown filtered metadata included');
 return parts.length?parts.join(' · '):'All eligible sources in the saved snapshot; no restrictive filters.';
}
