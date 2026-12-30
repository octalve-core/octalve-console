"use client";
import {useEffect,useRef,useState} from "react";
import {Check,ChevronDown,Plus,X} from "lucide-react";
import type {Integration} from "./catalog";
import {ProviderLogo} from "./ProviderLogo";
import {ProviderRequirements} from "./ProviderRequirements";
import {SecureConnectionSetup} from "./SecureConnectionSetup";
import {SavedConnectionActions} from "./SavedConnectionActions";
import {RegistrarCredentialRotation} from "./RegistrarCredentialRotation";
import {PaystackTestBindingPanel} from "../components/PaystackTestBindingPanel";
import {RegistrarQuotePanel} from "./RegistrarQuotePanel";
import type {DraftConnection} from "./connection-readback";

const accessStatus=(c:DraftConnection)=>c.state==="revoked"?"Access revoked":c.verification_status==="verified"?"Verified":c.verification_status==="recheck_required"?"Recheck access":c.supports_verification===false?"Credentials saved":"Awaiting verification";

export function ProviderSideSheet({item,onClose,drafts,overviewStatus,onSaved}:{item:Integration;onClose:()=>void;drafts:readonly DraftConnection[];draftSchemaAvailable:boolean;overviewStatus:"loading"|"ready"|"unavailable";onSaved:()=>void}){
 const element=useRef<HTMLDialogElement>(null),scroll=useRef<HTMLDivElement>(null);
 const [adding,setAdding]=useState(false),[selectedId,setSelectedId]=useState<string|null>(null);
 const active=drafts.filter(c=>c.state==="draft");
 const selected=drafts.find(c=>c.id===selectedId)??active.find(c=>c.verification_status!=="verified"&&c.supports_verification!==false)??active[0]??drafts[0];
 const showSetup=overviewStatus==="ready"&&(adding||!drafts.length);
 const showSaved=overviewStatus==="ready"||overviewStatus==="loading"&&drafts.length>0;
 useEffect(()=>{const dialog=element.current;if(dialog&&!dialog.open)dialog.showModal();return ()=>{if(dialog?.open)dialog.close();};},[item.slug]);
 function saved(id:string){setAdding(false);setSelectedId(id);scroll.current?.scrollTo({top:0});onSaved();}
 function select(id:string){setAdding(false);setSelectedId(id);scroll.current?.scrollTo({top:0});}
 return <dialog ref={element} onClose={onClose} aria-labelledby="integration-sheet-title"
  className="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-dvh w-full max-w-[38rem] border-0 bg-white p-0 text-console-ink shadow-2xl backdrop:bg-slate-950/55">
 <div className="flex h-full min-h-0 flex-col">
 <header className="flex shrink-0 items-center justify-between gap-3 border-b border-console-line px-5 py-4 sm:px-6">
  <div className="flex min-w-0 items-center gap-3"><ProviderLogo item={item}/><div className="min-w-0">
   <p className="text-xs text-console-muted">{item.category}</p>
   <h2 id="integration-sheet-title" className="truncate text-lg font-medium">{item.name}</h2>
  </div></div>
  <button type="button" aria-label="Close integration details" onClick={()=>element.current?.close()} className="rounded-lg border border-console-line p-2 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-console-primary"><X className="h-5 w-5"/></button>
 </header>
 <div ref={scroll} className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-5 sm:px-6">
  {overviewStatus!=="ready"?<div role="status" className="rounded-lg border border-console-line bg-slate-50 p-3 text-sm text-console-muted">
   {overviewStatus==="loading"?"Refreshing connections…":"Saved connections are temporarily unavailable. No new access has been confirmed."}
   {overviewStatus==="unavailable"?<button type="button" onClick={onSaved} className="ml-2 font-medium text-console-primary">Retry</button>:null}
  </div>:null}
  {showSaved?<div inert={overviewStatus!=="ready"} className="space-y-4">
   {drafts.length>0?<div className="flex flex-wrap items-center justify-between gap-2">
    <h3 className="text-sm font-medium">Connections <span className="ml-1 text-xs text-console-muted">{drafts.length}</span></h3>
    <button type="button" onClick={()=>{setAdding(v=>!v);scroll.current?.scrollTo({top:0});}} className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-console-line px-3 text-sm font-medium text-console-primary">{adding?"Cancel":<><Plus className="size-4"/>Add connection</>}</button>
   </div>:null}
   {drafts.length>1||adding&&drafts.length>0?<div className="grid gap-2" aria-label="Saved connections">
    {drafts.map(c=><button type="button" key={c.id} onClick={()=>select(c.id)} aria-pressed={!adding&&selected?.id===c.id}
      className={"flex min-w-0 items-center justify-between gap-3 rounded-lg border px-3 py-2.5 text-left "+(!adding&&selected?.id===c.id?"border-blue-300 bg-blue-50":"border-console-line bg-white")}>
      <span className="min-w-0"><span className="block break-words text-sm font-medium">{c.label}</span><span className="text-xs text-console-muted">{c.environment==="test"?"Test":"Live"} · {accessStatus(c)}</span></span>
      {!adding&&selected?.id===c.id?<Check className="size-4 shrink-0 text-console-primary"/>:null}
    </button>)}
   </div>:null}
   {showSetup?<SecureConnectionSetup item={item} onSaved={saved}/>:selected?<section key={selected.id+":"+selected.credential_version} aria-label="Selected connection" className="space-y-3">
    <div className="rounded-xl border border-console-line bg-slate-50 p-4">
     <div className="flex flex-wrap items-start justify-between gap-2"><h3 className="min-w-0 break-words text-base font-medium">{selected.label}</h3>
       <span className={"rounded-full px-2 py-1 text-xs "+(selected.verification_status==="verified"&&selected.state==="draft"?"bg-emerald-50 text-emerald-700":"bg-amber-50 text-amber-800")}>{accessStatus(selected)}</span>
     </div>
     <p className="mt-1 text-xs text-console-muted">{selected.environment==="test"?"Test":"Live"} account · Version {selected.credential_version}</p>
     {selected.last_verified_at&&selected.state==="draft"?<p className="mt-1 text-xs text-console-muted">Last verified: {new Date(selected.last_verified_at).toLocaleString("en-GB")}</p>:null}
    </div>
    <SavedConnectionActions connection={selected} onVerified={onSaved}/>
    {selected.supplier_balance?<div className="rounded-lg border border-console-line p-3 text-xs">
      <p className="font-medium">Supplier balance</p>
      {selected.supplier_balance.state==="unsupported"?<p className="mt-1 text-console-muted">Not exposed by supplier.</p>:selected.supplier_balance.state==="available"||selected.supplier_balance.state==="stale"?<>
       <div className="mt-2 grid grid-cols-2 gap-2">{Object.entries(selected.supplier_balance.balances??{}).map(([currency,amount])=><p key={currency} className="text-sm tabular-nums">{currency} {amount}</p>)}</div>
       {selected.supplier_balance.state==="stale"?<p className="text-amber-700">Last known balance — refresh pending.</p>:null}
      </>:<p className="mt-1 text-console-muted">{selected.supplier_balance.state==="unavailable"?"Balance unavailable":"Verify access to retrieve balance"}</p>}
      {selected.supplier_balance.checked_at?<p className="mt-1 text-console-muted">{new Date(selected.supplier_balance.checked_at).toLocaleString("en-GB")}</p>:null}
    </div>:null}
    <RegistrarCredentialRotation connection={selected} onSaved={onSaved}/>
    {item.slug==="cloudflare-registrar-live"&&selected.state==="draft"&&selected.verification_status==="verified"?<details className="rounded-xl border border-console-line p-3"><summary className="cursor-pointer text-sm font-medium">Supplier pricing</summary><RegistrarQuotePanel connectionId={selected.id}/></details>:null}
    {item.slug==="paystack"&&selected.environment==="test"&&selected.verification_status==="verified"?<PaystackTestBindingPanel embedded/>:null}
   </section>:null}
  </div>:null}
  <details className="rounded-xl border border-console-line p-3">
   <summary className="flex cursor-pointer list-none items-center justify-between text-sm font-medium">Provider information <ChevronDown className="size-4 text-console-muted"/></summary>
   <div className="mt-4"><ProviderRequirements item={item}/></div>
  </details>
 </div>
 <footer className="flex shrink-0 justify-end border-t border-console-line px-5 py-4 sm:px-6">
  <button type="button" onClick={()=>element.current?.close()} className="min-h-11 rounded-xl bg-console-primary px-5 py-2 text-sm font-medium text-white">Done</button>
 </footer>
 </div></dialog>;
}
