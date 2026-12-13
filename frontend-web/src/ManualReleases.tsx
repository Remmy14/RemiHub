import {useCallback,useEffect,useRef,useState} from "react";
import type {FormEvent} from "react";
import {authorizeManualReleaseProduction,getManualRelease,listManualReleases,retryManualRelease,submitManualRelease} from "./api/agentApi";
import type {ManualRelease} from "./api/agentApi";

export default function ManualReleases() {
  const [items,setItems]=useState<ManualRelease[]>([]);
  const [selected,setSelected]=useState<string|null>(null);
  const [detail,setDetail]=useState<ManualRelease|null>(null);
  const [error,setError]=useState<string|null>(null);
  const [busy,setBusy]=useState(false);
  const [components,setComponents]=useState<"backend"|"web_portal"|"backend_and_web">("backend");
  const [ref,setRef]=useState(""); const [commit,setCommit]=useState(""); const [base,setBase]=useState("");
  const [description,setDescription]=useState(""); const [source,setSource]=useState("Codex");
  const selectedRef=useRef<string|null>(null);
  const selectRelease=useCallback(async(id:string)=>{selectedRef.current=id;setSelected(id);setDetail(null);try{const row=await getManualRelease(id);if(selectedRef.current===id)setDetail(row)}catch(e){if(selectedRef.current===id)setError(e instanceof Error?e.message:"Unable to load release details.")}},[]);
  const refresh=useCallback(async()=>{try{const rows=await listManualReleases();setItems(rows);const chosen=selectedRef.current?rows.find(x=>x.id===selectedRef.current)??null:rows[0]??null;if(!chosen){if(selectedRef.current===null)setDetail(null);setError(null);return}if(selectedRef.current===null){selectedRef.current=chosen.id;setSelected(chosen.id)}const row=await getManualRelease(chosen.id);if(selectedRef.current===chosen.id)setDetail(row);setError(null)}catch(e){setError(e instanceof Error?e.message:"Unable to load releases.")}},[]);
  useEffect(()=>{void refresh();const t=window.setInterval(()=>void refresh(),5000);return()=>window.clearInterval(t)},[refresh]);
  const current=detail&&detail.id===selected?detail:items.find(x=>x.id===selected)??items[0]??null;
  const submit=async(e:FormEvent)=>{e.preventDefault();setBusy(true);setError(null);try{
    const created=await submitManualRelease({components,candidate_ref:ref.trim(),candidate_commit:commit.trim(),expected_baseline:base.trim(),description:description.trim(),provenance:{source_tool:source}});
    selectedRef.current=created.id;setSelected(created.id);setDetail(null);const [detailRow,rows]=await Promise.all([getManualRelease(created.id),listManualReleases()]);setItems(rows);if(selectedRef.current===created.id)setDetail(detailRow);setRef("");setCommit("");setDescription("");
  }catch(x){setError(x instanceof Error?x.message:"Unable to submit release.")}finally{setBusy(false)}};
  const retry=async()=>{if(!current)return;setBusy(true);setError(null);try{await retryManualRelease(current.id);await refresh()}catch(x){setError(x instanceof Error?x.message:"Retry failed.")}finally{setBusy(false)}};
  const retryEvidence=current?.state==="validation_failed"?current.validation_evidence:current?.state==="review_failed"?current.review_evidence:current?.state==="qa_failed"?current.qa_evidence:current?.state==="production_failed"?current.production_evidence:null;
  const retryFailure=retryEvidence&&typeof retryEvidence.failure==="object"?retryEvidence.failure as Record<string,unknown>:null;
  const canRetry=!!current&&["validation_failed","review_failed","qa_failed","production_failed"].includes(current.state)&&retryFailure?.failure_class!=="candidate_failure";
  const authorize=async()=>{const target=current;if(!target)return;const confirmation=`Authorize production for ${target.description}?\nRelease: ${target.id}\nCommit: ${target.candidate_commit}\nDigest: ${target.candidate_digest}`;if(!window.confirm(confirmation))return;setBusy(true);setError(null);try{await authorizeManualReleaseProduction(target);await refresh()}catch(x){setError(x instanceof Error?x.message:"Authorization failed.")}finally{setBusy(false)}};
  return <section className="space-y-4" aria-label="Manual releases">
    <header><h2 className="text-xl font-bold">Manual releases</h2><p className="text-sm text-slate-600">Submit an exact RemiHub commit for trusted validation, independent review, QA, and separately authorized production deployment.</p></header>
    {error&&<div role="alert" className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">{error}</div>}
    <form onSubmit={submit} className="grid gap-3 rounded border bg-white p-4 md:grid-cols-2">
      <label className="text-sm font-semibold">Scope<select value={components} onChange={e=>setComponents(e.target.value as typeof components)} className="mt-1 block w-full rounded border p-2"><option value="backend">Backend</option><option value="web_portal">Web portal</option><option value="backend_and_web">Backend + web portal</option></select></label>
      <label className="text-sm font-semibold">Imported candidate ref<input required value={ref} onChange={e=>setRef(e.target.value)} placeholder="refs/heads/manual-import/<import-uuid>" className="mt-1 block w-full rounded border p-2 font-mono text-xs"/></label>
      <label className="text-sm font-semibold">Candidate commit<input required pattern="[0-9a-f]{40}" value={commit} onChange={e=>setCommit(e.target.value)} className="mt-1 block w-full rounded border p-2 font-mono text-xs"/></label>
      <label className="text-sm font-semibold">Expected production baseline<input required pattern="[0-9a-f]{40}" value={base} onChange={e=>setBase(e.target.value)} className="mt-1 block w-full rounded border p-2 font-mono text-xs"/></label>
      <label className="text-sm font-semibold md:col-span-2">Description<textarea required maxLength={4000} value={description} onChange={e=>setDescription(e.target.value)} rows={3} className="mt-1 block w-full rounded border p-2"/></label>
      <label className="text-sm font-semibold">Source tool<input value={source} onChange={e=>setSource(e.target.value)} maxLength={500} className="mt-1 block w-full rounded border p-2"/></label>
      <div className="md:col-span-2"><button disabled={busy} className="rounded bg-blue-700 px-4 py-2 text-sm font-bold text-white disabled:opacity-50">{busy?"Working...":"Submit release candidate"}</button></div>
    </form>
    <div className="grid gap-4 lg:grid-cols-[minmax(16rem,20rem)_minmax(0,1fr)]">
      <section className="rounded border bg-white p-3"><div className="mb-2 flex justify-between"><h3 className="font-bold">Release history</h3><button type="button" onClick={()=>void refresh()} className="text-sm text-blue-700">Refresh</button></div>
        {items.length===0?<p className="text-sm text-slate-500">No manual releases submitted.</p>:items.map(x=><button key={x.id} type="button" onClick={()=>void selectRelease(x.id)} className={`mb-2 block w-full rounded border p-3 text-left ${x.id===current?.id?"border-blue-500 bg-blue-50":"border-slate-200"}`}><span className="block font-semibold">{x.description}</span><span className="block font-mono text-xs">{x.candidate_commit.slice(0,12)}</span><span className="text-xs">{x.state.replace(/_/g," ")}</span></button>)}
      </section>
      {current?<section className="space-y-3 rounded border bg-white p-4"><div className="flex flex-wrap justify-between gap-3"><div><h3 className="font-bold">{current.description}</h3><p className="text-sm">{current.components.replace(/_/g," ")} / {current.state.replace(/_/g," ")}</p></div>{canRetry&&<button disabled={busy} type="button" onClick={()=>void retry()} className="rounded bg-amber-700 px-3 py-2 text-sm font-bold text-white">Retry stage</button>}{current.state==="awaiting_production_authorization"&&<button disabled={busy} type="button" onClick={()=>void authorize()} className="rounded bg-emerald-700 px-3 py-2 text-sm font-bold text-white">Authorize production</button>}</div>
        <dl className="grid gap-2 break-all font-mono text-xs sm:grid-cols-2"><div><dt>Release ID</dt><dd>{current.id}</dd></div><div><dt>Candidate</dt><dd>{current.candidate_commit}</dd></div><div><dt>Baseline</dt><dd>{current.expected_baseline}</dd></div><div><dt>Tree</dt><dd>{current.candidate_tree}</dd></div><div><dt>Digest</dt><dd>{current.candidate_digest}</dd></div><div><dt>Source ref</dt><dd>{current.candidate_ref}</dd></div></dl>
        <div className="grid gap-2 md:grid-cols-2">{(["validation_evidence","review_evidence","qa_evidence","production_evidence","github_sync_evidence","rollback_evidence"] as const).map(k=><section key={k} className="rounded bg-slate-50 p-3"><h4 className="font-bold capitalize">{k.replace("_evidence","").replace(/_/g," ")}</h4><pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap break-words text-xs">{current[k]?JSON.stringify(current[k],null,2):"Not available"}</pre></section>)}</div>
        <section><h4 className="font-bold">Production authorization</h4>{(current.authorizations??[]).length===0?<p className="text-xs text-slate-500">Not authorized.</p>:<ul className="mt-2 space-y-1 text-xs">{(current.authorizations??[]).map((item,i)=><li key={String(item.id??i)} className="rounded bg-slate-50 p-2">{String(item.decision)} by {String(item.decided_by)} at {String(item.created_at)}{item.notes?` — ${String(item.notes)}`:""}</li>)}</ul>}</section>
        <section><h4 className="font-bold">Release events</h4><ol className="mt-2 space-y-2">{(current.events??[]).map((event,i)=><li key={String(event.id??i)} className="rounded bg-slate-50 p-2 text-xs"><strong>{String(event.event_type??"event").replace(/\\./g," ")}</strong><pre className="whitespace-pre-wrap">{JSON.stringify(event.payload??{},null,2)}</pre></li>)}</ol></section>
      </section>:<p className="rounded border bg-white p-5 text-sm text-slate-500">Submitted releases show their stage and evidence here.</p>}
    </div>
  </section>;
}

