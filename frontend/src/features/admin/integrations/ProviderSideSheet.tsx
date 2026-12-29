"use client";
import {useEffect,useRef} from "react";
import {X} from "lucide-react";
import type {Integration} from "./catalog";
import {ProviderLogo} from "./ProviderLogo";
import {ProviderRequirements} from "./ProviderRequirements";
import {SecureConnectionSetup} from "./SecureConnectionSetup";
import {SavedConnectionActions} from "./SavedConnectionActions";
import {RegistrarCredentialRotation} from "./RegistrarCredentialRotation";
import {PaystackTestBindingPanel} from "../components/PaystackTestBindingPanel";
import {RegistrarQuotePanel} from "./RegistrarQuotePanel";
import type {DraftConnection} from "./connection-readback";
export function ProviderSideSheet({item,onClose,drafts,overviewStatus,onSaved}:{item:Integration;onClose:()=>void;drafts:readonly DraftConnection[];draftSchemaAvailable:boolean;overviewStatus:"loading"|"ready"|"unavailable";onSaved:()=>void}){
 const element=useRef<HTMLDialogElement>(null);
 useEffect(()=>{const dialog=element.current;if(dialog&&!dialog.open)dialog.showModal();return ()=>{if(dialog?.open)dialog.close();};},[item.slug]);
 return <dialog ref={element} onClose={onClose} aria-labelledby="integration-sheet-title"
  className="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-dvh w-full max-w-[38rem] border-0 bg-white p-0 text-console-ink shadow-2xl backdrop:bg-slate-950/55">
 <div className="flex h-full min-h-0 flex-col">
 <header className="flex shrink-0 items-center justify-between gap-3 border-b border-console-line px-5 py-4 sm:px-6">
  <div className="flex min-w-0 items-center gap-3"><ProviderLogo item={item}/><div className="min-w-0">
   <p className="text-xs text-console-muted">{item.category}</p>
   <h2 id="integration-sheet-title" className="truncate text-lg font-medium">{item.name}</h2>
  </div></div>
  <button type="button" aria-label="Close integration details" onClick={()=>element.current?.close()}
   className="rounded-lg border border-console-line p-2 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-console-primary"><X className="h-5 w-5"/></button>
 </header>
 <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-5 sm:px-6">
  <div className="rounded-xl bg-blue-50 p-4">
   <p className="text-sm font-medium">Connect {item.name}</p>
   <p className="mt-1 text-xs leading-5 text-slate-700">Enter your provider account details, save them securely and verify access. Saving a connection does not change your provider settings or purchase services.</p>
  </div>
  {overviewStatus!=="ready"?<p role="status" className="rounded-xl border border-console-line bg-slate-50 p-3 text-xs text-console-muted">
   {overviewStatus==="loading"?"Loading saved connections…":"Saved connections are temporarily unavailable. No new access has been confirmed."}
  </p>:null}
  {drafts.length?<section aria-label="Saved connections" className="space-y-3">
   <h3 className="text-sm font-medium">Your saved connections</h3>
   {drafts.map(c=><div key={c.id} className="rounded-xl border border-console-line bg-slate-50 p-3">
    <p className="text-sm font-medium">{c.label}</p>
    <p className="mt-1 text-xs text-console-muted">{c.environment==="test"?"Test":"Live"} account · Version {c.credential_version} · {c.state==="revoked"?"Access revoked":c.verification_status==="verified"?"Verified":c.verification_status==="recheck_required"?"Recheck access":c.supports_verification===false?"Credentials saved":"Awaiting verification"}</p>
    {c.last_verified_at&&c.state==="draft"?<p className="mt-1 text-xs text-console-muted">Last verified: {new Date(c.last_verified_at).toLocaleString("en-GB")}</p>:null}
    {c.supplier_balance?<div className="mt-3 rounded-lg border border-console-line bg-white p-3 text-xs">
      <p className="font-medium">Supplier balance</p>
      {c.supplier_balance.state==="unsupported"?<p className="mt-1 text-console-muted">Not exposed by the supplier API.</p>:c.supplier_balance.state==="available"||c.supplier_balance.state==="stale"?<>
       <div className="mt-2 grid grid-cols-2 gap-2">{Object.entries(c.supplier_balance.balances??{}).map(([currency,amount])=><p key={currency} className="text-sm tabular-nums">{currency} {amount}</p>)}</div>
       {c.supplier_balance.state==="stale"?<p className="text-amber-700">Last known balance — refresh pending.</p>:null}
      </>:<p className="mt-1 text-console-muted">{c.supplier_balance.state==="unavailable"?"Balance unavailable":"Verify access to retrieve balance"}</p>}
      {c.supplier_balance.checked_at?<p className="mt-1 text-console-muted">{new Date(c.supplier_balance.checked_at).toLocaleString("en-GB")}</p>:null}
    </div>:null}
    <SavedConnectionActions connection={c} onVerified={onSaved}/>
    <RegistrarCredentialRotation connection={c} onSaved={onSaved}/>
    {item.slug==="cloudflare-registrar-live"&&c.state==="draft"?<RegistrarQuotePanel connectionId={c.id}/>:null}
   </div>)}
   <p className="text-xs text-console-muted">Verify each saved connection before use. Account creation, DNS changes and purchases require separate approval.</p>
  </section>:null}
  <SecureConnectionSetup item={item} onSaved={onSaved}/>
  {item.slug==="paystack"&&drafts.some(c=>c.environment==="test"&&c.verification_status==="verified")?<PaystackTestBindingPanel embedded/>:null}
  <ProviderRequirements item={item}/>
 </div>
 <footer className="flex shrink-0 items-center justify-between gap-3 border-t border-console-line px-5 py-4 sm:px-6">
  <span className="text-xs text-console-muted">Provider changes require approval</span>
  <button type="button" onClick={()=>element.current?.close()} className="min-h-11 rounded-xl bg-console-primary px-5 py-2 text-sm font-medium text-white">Done</button>
 </footer>
 </div></dialog>;
}
