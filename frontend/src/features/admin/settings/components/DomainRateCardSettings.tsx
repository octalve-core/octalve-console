"use client";

import Link from "next/link";
import {useEffect,useState,type FormEvent} from "react";
import {AlertTriangle,CheckCircle2,RefreshCcw,ShieldCheck,Globe,Search,PlugZap} from "lucide-react";
import {api} from "@/lib/api/client";
import {readConnectionOverview,type DraftConnection} from "../../integrations/connection-readback";
import {BulkRegistrarPricing} from "./BulkRegistrarPricing";
import {RegistrarQuotePanel} from "../../integrations/RegistrarQuotePanel";

type Period="1"|"2"|"5"|"10";
type Prices=Record<Period,string|null>;
type RateCard={
 tld:string;description:string;currency:"NGN";registration:Prices;renewal:Prices;
 transfer_price:string;revision:number;updated_at:string;publication:"inactive_draft";
 registrar_quote_verified:false;checkout_enabled:false;
 published_prices?:{registration:string;renewal:string;transfer:string}|null;
 published_registrar?:{connection_id:string;credential_version:number;revision:number}|null;
};
type RateResponse={results:RateCard[];truncated:boolean;currency:"NGN";checkout_enabled:false};
const TERMS:Period[]=["1","2","5","10"];
const EMPTY:Prices={"1":"","2":null,"5":null,"10":null};
function blank():RateCard{
 return {tld:"",description:"",currency:"NGN",registration:{...EMPTY},
  renewal:{...EMPTY},transfer_price:"",revision:0,updated_at:"",
  publication:"inactive_draft",registrar_quote_verified:false,checkout_enabled:false};
}
const field="min-h-11 w-full rounded-xl border border-console-line bg-white px-3 py-2 text-sm text-console-ink focus-visible:outline-2 focus-visible:outline-console-primary";
export function DomainRateCardSettings(){
 const [cards,setCards]=useState<RateCard[]>([]);
 const [search,setSearch]=useState("");
 const [selected,setSelected]=useState("");
 const [draft,setDraft]=useState<RateCard>(blank);
 const [loading,setLoading]=useState(true);
 const [saving,setSaving]=useState(false);
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");
 const [truncated,setTruncated]=useState(false);
 const [registrars,setRegistrars]=useState<DraftConnection[]>([]);
 const [registrarId,setRegistrarId]=useState("");
 const [registrarError,setRegistrarError]=useState("");
 const [availableTlds,setAvailableTlds]=useState<string[]>([]);
 const [policyLoading,setPolicyLoading]=useState(false);
 useEffect(()=>{
  setAvailableTlds([]);setRegistrarError("");
  if(!registrarId){setPolicyLoading(false);return;}
  let active=true;setPolicyLoading(true);
  void api.get<{supported_tlds:string[]}>("/providers/connections/"+encodeURIComponent(registrarId)+"/registrar-policy/").then(result=>{
   if(!Array.isArray(result.supported_tlds))throw Error();
   if(active)setAvailableTlds(result.supported_tlds.filter(t=>typeof t==="string"&&/^\.[a-z0-9]+$/.test(t)));
  }).catch(()=>{if(active)setRegistrarError("Supplier extension list unavailable.");}).finally(()=>{if(active)setPolicyLoading(false);});
  return()=>{active=false;};
 },[registrarId]);
 async function load(prefer?:string){
  setLoading(true);setError("");
  try{
   const result=await api.get<RateResponse>("/domains/admin/tld-price-cards/");
   if(!result||!Array.isArray(result.results)||result.currency!=="NGN"||
      result.checkout_enabled!==false)throw Error("Invalid rate-card response");
   setCards(result.results);setTruncated(result.truncated===true);
   const chosen=prefer??selected;
   const row=result.results.find(item=>item.tld===chosen);
   if(row){setSelected(row.tld);setDraft({...row,registration:{...row.registration},renewal:{...row.renewal}});}
   else if(!prefer&&result.results.length&&!selected){
    const first=result.results[0];setSelected(first.tld);
    setDraft({...first,registration:{...first.registration},renewal:{...first.renewal}});
   }else{setSelected("");setDraft(blank());}
  }catch{setError("Unable to load protected TLD pricing. Your permissions or the API may not be ready.");}
  finally{setLoading(false);}
 }
 useEffect(()=>{void load();/* load is intentionally mount-only */},[]);// eslint-disable-line react-hooks/exhaustive-deps
 useEffect(()=>{
  let active=true;
  void readConnectionOverview().then(({connections})=>{
   if(active)setRegistrars(connections.filter(connection=>["cloudflare-registrar-live","resellerclub"].includes(connection.adapter_key)&&
    connection.environment==="live"&&connection.state==="draft"&&connection.credential_configured&&connection.verification_status==="verified"));
  }).catch(()=>{if(active)setRegistrarError("Registrar connections could not be loaded.");});
  return ()=>{active=false;};
 },[]);
 function choose(value:string){
  setNotice("");setError("");setSelected(value);
  const item=cards.find(row=>row.tld===value);
  setDraft(item?{...item,registration:{...item.registration},renewal:{...item.renewal}}:blank());
 }
 function setPrice(field:"registration"|"renewal",period:Period,value:string){
  setDraft(prev=>({...prev,[field]:{...prev[field],[period]:value}}));
 }
 async function save(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(saving||loading)return;
  const form=e.currentTarget;
  const formData=new FormData(form);
  const password=String(formData.get("confirm_password")||"");
  const totp_code=String(formData.get("totp_code")||"");
  const cleanup=(value:Prices)=>Object.fromEntries(
   TERMS.map(year=>[year,value[year]?.trim()||null])) as Prices;
  const registration=cleanup(draft.registration);
  const renewal=cleanup(draft.renewal);
  if(!registration["1"]||!renewal["1"]||!draft.transfer_price.trim()){
   setError("Enter one-year registration, renewal and transfer prices.");return;
  }
  setSaving(true);setError("");setNotice("");
  try{
   const saved=await api.post<RateCard>("/domains/admin/tld-price-cards/",{
    tld:draft.tld.trim(),description:draft.description,
    registration,renewal,transfer_price:draft.transfer_price.trim(),
    expected_revision:draft.revision,confirm_password:password,totp_code
   });
   if(saved.publication!=="inactive_draft"||saved.checkout_enabled!==false||
      saved.tld!==draft.tld.trim()||saved.revision!==draft.revision+1)
    throw Error("Invalid save receipt");
   setNotice("Saved and audited as a draft. No registrar quote, charge or domain purchase was enabled.");
   setSelected(saved.tld);setDraft(saved);
   setCards(prev=>[saved,...prev.filter(item=>item.tld!==saved.tld)]
    .sort((a,b)=>a.tld.localeCompare(b.tld)));
  }catch{setError("Price card could not be saved. Check your Super Admin password and latest revision; refresh if another administrator edited it.");}
  finally{
   const passwordInput=form.elements.namedItem("confirm_password");
   if(passwordInput instanceof HTMLInputElement)passwordInput.value="";
   const totpInput=form.elements.namedItem("totp_code");
   if(totpInput instanceof HTMLInputElement)totpInput.value="";
   setSaving(false);
  }
 }
 return <section className="min-w-0 space-y-5 xl:col-span-3" aria-label="TLD price management">
  <div className="overflow-hidden rounded-2xl border border-console-line bg-white shadow-sm">
   <div className="bg-slate-950 px-5 py-6 text-white sm:px-7">
    <div className="flex flex-wrap items-center justify-between gap-4">
     <div><div className="flex items-center gap-2 text-xs font-medium text-blue-200"><Globe className="h-4 w-4"/>Domain commerce</div>
      <h2 className="mt-2 text-2xl font-medium tracking-tight">Registrar Management Centre</h2>
      <p className="mt-1 max-w-xl text-sm text-slate-300">Connect verified registrars, manage extension costs and publish supplier-bound retail prices.</p></div>
     <Link href="/admin/integrations?category=Domains" className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-white px-4 py-2 text-sm font-medium text-slate-900"><PlugZap className="h-4 w-4"/>Connect registrar</Link>
    </div>
   </div>
   <div className="grid grid-cols-2 divide-x divide-console-line border-b border-console-line sm:grid-cols-3">
    {[["Verified live registrars",registrars.length],["Saved extensions",cards.length],["Published routes",cards.filter(c=>c.published_registrar).length]].map(([label,value])=><div key={label} className="p-4"><p className="text-xl font-medium tabular-nums">{loading?"—":value}</p><p className="text-xs text-console-muted">{label}</p></div>)}
   </div>
   <div className="p-4">
    <label className="relative block"><span className="sr-only">Search saved extensions</span><Search className="absolute left-3 top-3.5 h-4 w-4 text-console-muted"/><input className={field+" pl-10"} value={search} onChange={e=>setSearch(e.target.value)} placeholder="Search extensions, e.g. .com"/></label>
    <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
     {cards.filter(c=>c.tld.includes(search.toLowerCase())).map(c=><button key={c.tld} type="button" aria-pressed={selected===c.tld} onClick={()=>choose(c.tld)} className={"rounded-xl border p-3 text-left "+(selected===c.tld?"border-console-primary bg-blue-50":"border-console-line hover:bg-slate-50")}><div className="flex items-center justify-between gap-2"><span className="font-medium">{c.tld}</span><span className={"rounded-full px-2 py-1 text-[10px] "+(c.published_registrar?"bg-emerald-50 text-emerald-700":"bg-slate-100 text-slate-600")}>{c.published_registrar?"Published":"Draft"}</span></div><p className="mt-2 text-xs text-console-muted">{c.published_prices?"NGN "+c.published_prices.registration+" / year":"No published price"}</p></button>)}
    </div>
    {!loading&&!cards.filter(c=>c.tld.includes(search.toLowerCase())).length?<p className="py-3 text-sm text-console-muted">No matching saved extensions.</p>:null}
    <div className="mt-4 border-t border-console-line pt-4"><label className="block text-xs font-medium">Verified live registrar<select className={field+" mt-1"} value={registrarId} onChange={e=>setRegistrarId(e.target.value)}><option value="">Choose a registrar</option>{registrars.map(registrar=><option key={registrar.id} value={registrar.id}>{registrar.label}</option>)}</select></label>
    {registrarError?<p role="alert" className="mt-2 text-xs text-rose-700">{registrarError}</p>:null}
    {policyLoading?<p className="mt-2 text-xs text-console-muted">Loading supported extensions…</p>:null}
    {availableTlds.length?<div className="mt-3"><p className="mb-2 text-xs text-console-muted">Supported extensions · select to prepare a rate card and retrieve a live quote.</p><div className="flex flex-wrap gap-2">{availableTlds.map(tld=><button key={tld} type="button" onClick={()=>{if(cards.some(c=>c.tld===tld))choose(tld);else{choose("");setDraft({...blank(),tld});}}} className="rounded-lg border border-console-line px-3 py-2 text-xs font-medium text-console-primary hover:bg-blue-50">{tld}</button>)}</div></div>:null}</div>
    <button type="button" onClick={()=>choose("")} className="mt-3 rounded-xl border border-console-line px-4 py-2 text-sm font-medium text-console-primary">Add extension</button>
   </div>
  </div>
  <BulkRegistrarPricing registrarId={registrarId} cards={cards} onImported={()=>void load(selected)}/>
  <div className="rounded-2xl border border-console-line bg-white p-5 shadow-sm">
   <div className="flex flex-wrap items-start justify-between gap-3">
    <div>
     <h2 className="text-base font-medium text-console-ink">TLD registration and renewal rates</h2>
     <p className="mt-1 max-w-2xl text-xs leading-5 text-console-muted">
      Set NGN totals for 1, 2, 5 or 10 years. Use blank for terms the registrar cannot offer.
      These are internal drafts—not real-time availability, executable quotes or checkout prices.
     </p>
    </div>
    <button type="button" onClick={()=>void load(selected)} disabled={loading||saving}
     className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-console-line px-3 text-xs font-medium text-console-primary disabled:opacity-50">
     <RefreshCcw className="h-4 w-4"/>Refresh</button>
   </div>
   {error?<p role="alert" className="mt-4 flex items-start gap-2 text-xs text-rose-700">
    <AlertTriangle className="h-4 w-4 shrink-0"/>{error}</p>:null}
   {notice?<p role="status" className="mt-4 flex items-start gap-2 text-xs text-emerald-700">
    <CheckCircle2 className="h-4 w-4 shrink-0"/>{notice}</p>:null}
   {truncated?<p className="mt-3 text-xs text-amber-700">More than 300 TLDs exist. Contact an operator before editing further records.</p>:null}
   {loading?<p role="status" className="mt-4 text-xs text-console-muted">Loading saved rate cards…</p>:null}
   {!loading?<form onSubmit={save} autoComplete="off" className="mt-5 space-y-5">
    <div className="grid gap-4 md:grid-cols-2">
     <label className="text-xs text-console-ink">Choose a saved TLD or create a new draft
      <select className={field+" mt-1"} value={selected} onChange={e=>choose(e.target.value)}>
       <option value="">New TLD price card</option>
       {cards.map(item=><option key={item.tld} value={item.tld}>{item.tld} (revision {item.revision})</option>)}
      </select>
     </label>
     <label className="text-xs text-console-ink">TLD
      <input required className={field+" mt-1"} value={draft.tld} disabled={Boolean(selected)}
       onChange={e=>setDraft(prev=>({...prev,tld:e.target.value.toLowerCase()}))}
       pattern="\.[a-z0-9.-]+" maxLength={50} placeholder=".com or .com.ng" autoComplete="off"/>
     </label>
    </div>
    <label className="block text-xs text-console-ink">Internal note (optional)
     <input value={draft.description} onChange={e=>setDraft(prev=>({...prev,description:e.target.value}))}
      className={field+" mt-1"} maxLength={500} placeholder="Registrar programme or pricing notes"/>
    </label>
    <div className="grid gap-4 lg:grid-cols-2">
     {(["registration","renewal"] as const).map(operation=><fieldset key={operation}
      className="min-w-0 rounded-xl border border-console-line p-4">
      <legend className="px-1 text-sm font-medium capitalize text-console-ink">{operation} price · NGN total</legend>
      <div className="grid gap-3 sm:grid-cols-2">
       {TERMS.map(year=><label key={year} className="block text-xs text-console-ink">
        {year} {year==="1"?"year":"years"} {year==="1"?"(required)":"(optional)"}
        <input type="text" inputMode="decimal" className={field+" mt-1"} required={year==="1"}
         pattern="(?:0|[1-9][0-9]{0,7})\.[0-9]{2}"
         value={draft[operation][year]??""} placeholder="0.00"
         onChange={e=>setPrice(operation,year,e.target.value)}/>
       </label>)}
      </div>
     </fieldset>)}
    </div>
    <div className="grid gap-3 md:grid-cols-2 md:items-end">
     <label className="text-xs text-console-ink">One-year transfer price · NGN
      <input type="text" inputMode="decimal" required
       pattern="(?:0|[1-9][0-9]{0,7})\.[0-9]{2}"
       className={field+" mt-1"} placeholder="0.00" value={draft.transfer_price}
       onChange={e=>setDraft(prev=>({...prev,transfer_price:e.target.value}))}/>
     </label>
     <p className="rounded-lg bg-slate-50 p-3 text-xs leading-5 text-console-muted">
      Existing domains cannot be renewed or registered using these prices without a fresh
      approved registrar quote, supplier fulfillment and confirmed payment.
     </p>
    </div>
    <div className="flex flex-wrap items-end justify-between gap-4 border-t border-console-line pt-4">
     <label className="block min-w-0 sm:min-w-60 flex-1 text-xs text-console-ink">
      Super Admin account password
      <input name="confirm_password" type="password" required autoComplete="off" className={field+" mt-1"}/>
     </label>
     <label className="block min-w-0 sm:min-w-52 flex-1 text-xs text-console-ink">
      Fresh six-digit authenticator code
      <input name="totp_code" inputMode="numeric" type="text" pattern="[0-9]{6}"
       maxLength={6} required autoComplete="one-time-code" className={field+" mt-1"}/>
     </label>
     <button type="submit" disabled={saving} className="min-h-11 rounded-xl bg-console-primary px-5 py-2 text-sm font-medium text-white disabled:opacity-50">
      {saving?"Saving and auditing…":"Save draft prices"}
     </button>
    </div>
    <div className="flex items-center gap-2 text-xs text-console-muted">
     <ShieldCheck className="h-4 w-4 text-console-primary"/>
     Saving a draft preserves the published provider and retail prices. Every edit is audited.
    </div>
   </form>:null}
  </div>
  {selected&&draft.tld===selected?<div className="rounded-2xl border border-console-line bg-white p-5">
   <h2 className="text-base font-medium text-console-ink">Public registrar for {selected}</h2>
   <p className="mt-1 text-xs text-console-muted">{draft.published_registrar?"This extension has a published route; execution depends on the supplier and payment policy.":"This extension has no published registrar."}</p>
   {registrarId?<RegistrarQuotePanel key={`${selected}:${registrarId}`} connectionId={registrarId} publication={{
     tld:selected,revision:draft.revision,published:Boolean(draft.published_registrar),onChanged:()=>void load(selected),
   }}/>:null}
  </div>:null}
 </section>;
}
