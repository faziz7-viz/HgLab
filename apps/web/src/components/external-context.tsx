import {useId} from 'react';
import type {ExternalContext,ExternalEntity,ExternalFieldCitation,ExternalPublication,ExternalSelection} from '../lib/external-context';

const statusText:Record<ExternalContext['status'],string>={
 complete:'Complete for this query',
 empty:'No records returned',
 partial:'Partial coverage',
 needs_review:'Scope needs review',
 schema_changed:'Provider schema changed',
 auth_required:'Provider authorization required',
 unavailable:'Context unavailable',
};
const publicationText:Record<ExternalPublication['status'],string>={
 matched:'Matched to a saved paper',
 ambiguous:'Multiple saved papers share this PMID',
 unmatched:'No exact PMID in the saved sources',
 missing:'Publication identifier unavailable',
 unsupported:'Identifier cannot be reconciled to a PMID',
};

function FieldCitations({citations}:{citations:ExternalFieldCitation[]}){
 return <ul className="small">{citations.map(c=><li key={c.field}>
  <strong>{c.field}</strong> · exchange {c.exchange_index} · <code>{c.pointer}</code><br/>
  Response SHA-256 <code>{c.raw_sha256}</code><br/>
  Value SHA-256 <code>{c.value_sha256}</code>
 </li>)}</ul>;
}
function CandidateList({title,entities}:{title:string;entities:ExternalEntity[]}){
 return <><p><strong>{title}</strong></p>{entities.length?<ul>{entities.map(entity=><li key={entity.id}><span>{entity.label??'Label unavailable'} · <code>{entity.id}</code></span><details><summary>Candidate field citations</summary><FieldCitations citations={entity.provenance}/></details></li>)}</ul>:<p className="small muted">No saved candidates.</p>}</>;
}
function ScopeEntity({title,requested,requestedId,entity}:{title:string;requested:string;requestedId?:string|null;entity:ExternalSelection|null}){
 return <div><dt>{title}</dt><dd>{requested}{requestedId&&<> · requested <code>{requestedId}</code></>}<br/>
  {entity?<>{entity.label} · <code>{entity.id}</code> · {entity.selection==='explicit_operator'?'operator selected':'unique exact label'}</>:'Confirmation unavailable'}
 </dd></div>;
}

function PublicationLink({publication:p}:{publication:ExternalPublication}){
 const pmid=p.identifier&&/^[0-9]{1,12}$/.test(p.identifier)?p.identifier:null;
 return <li>{pmid?<a href={`https://pubmed.ncbi.nlm.nih.gov/${pmid}/`} target="_blank" rel="noopener noreferrer">PubMed PMID {pmid} ↗</a>:p.identifier&&<code>{p.identifier}</code>}
  {p.identifier&&' · '}{publicationText[p.status]}
  {p.status==='matched'&&<><br/>Frozen document <code>{p.document_id}</code> · metadata revision <code>{p.metadata_revision_id}</code>
   <br/>{p.study_ids.length?<>Reviewed study links {p.study_ids.map(id=><code key={id}>{id}{' '}</code>)}</>:'Study identity unknown'}
  </>}
 </li>;
}

/** Displays the saved database context as its own source, outside the paper claim and count UI. */
export function ExternalContextPanel({context:x,inBrief=false}:{context:ExternalContext;inBrief?:boolean}){
 const headingId=useId(),Heading=inBrief?'h4':'h2';
 return <section className={inBrief?'run-external-context':'surface run-publication run-external-context'} aria-labelledby={headingId}>
  <div className="section-title"><Heading id={headingId}>External database context</Heading><span className="pill subtle">Open Targets</span></div>
  <p><strong>{statusText[x.status]}.</strong> {x.status==='needs_review'?'Review the candidate IDs before choosing a scope for a new run.':x.status==='partial'?'The saved records cover part of the provider query.':null}</p>
  {x.error_code&&<p className="inline-note">Provider outcome: {x.error_code.toLowerCase().replaceAll('_',' ')}.</p>}
  <p className="small muted">Matches refer to papers already in the frozen source boundary. Paper, study, cohort and participant counts stay fixed. Effect direction, ancestry, year, human status and full-text coverage are unknown for these records.</p>
  <dl className="source-metadata">
   <ScopeEntity title="Target" requested={x.request.target_label} requestedId={x.request.selected_target_id} entity={x.target}/>
   <ScopeEntity title="Phenotype" requested={x.request.phenotype_label} requestedId={x.request.selected_phenotype_id} entity={x.phenotype}/>
   <div><dt>Retrieved</dt><dd>{x.retrieved_at?<time dateTime={x.retrieved_at}>{x.retrieved_at}</time>:'Time unavailable'}</dd></div>
   <div><dt>Provider release</dt><dd>{x.release?`${x.release.year}.${x.release.month}${x.release.iteration?`.${x.release.iteration}`:''}`:'Release unavailable'}</dd></div>
   <div><dt>Provider records retrieved</dt><dd>{x.returned}{x.reported_total===null?'':` of ${x.reported_total} reported`} · {x.pages} {x.pages===1?'page':'pages'}</dd></div>
   <div><dt>Excluded by filters</dt><dd>{x.excluded_by_filters}</dd></div>
  </dl>
  {x.records.length>0&&<ol className="external-record-list">{x.records.map((record,index)=><li className="external-record" key={`${record.id}:${index}`}>
   <strong>{record.datasource_id}</strong> · {record.datatype_id}<br/><span className="small">Record <code>{record.id}</code> · provider-defined score {record.score}</span>
   <ul className="small">{record.publications.map((p,i)=><PublicationLink key={i} publication={p}/>)}</ul>
   <details><summary>Record field citations</summary><FieldCitations citations={record.provenance}/></details>
  </li>)}</ol>}
  {x.records.length===0&&x.excluded_by_filters>0&&<p className="inline-note">All retrieved records were excluded by the saved filters.</p>}
  {x.records.length>0&&<p className="small muted">The database score follows the provider’s scoring method. Paper support and overlap are assessed separately.</p>}
  <details open={x.status==='needs_review'||undefined}><summary>Candidate identifiers and source provenance</summary>
   <CandidateList title="Target candidates" entities={x.candidates.targets}/>
   <CandidateList title="Phenotype candidates" entities={x.candidates.diseases}/>
   {x.release_provenance&&<FieldCitations citations={[x.release_provenance]}/>}
   <dl className="source-metadata">
    <div><dt>Saved context SHA-256</dt><dd><code>{x.payload_sha256}</code></dd></div>
    <div><dt>Provider contract SHA-256</dt><dd><code>{x.contract_sha256}</code></dd></div>
   </dl>
   <p className="small"><a href="https://platform-docs.opentargets.org/data-access/model-context-protocol" target="_blank" rel="noopener noreferrer">Open Targets source documentation ↗</a></p>
  </details>
  <p className="small muted">Open Targets cost is unknown.</p>
 </section>;
}
