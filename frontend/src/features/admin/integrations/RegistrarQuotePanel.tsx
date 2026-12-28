"use client";

import {useState,type FormEvent} from "react";
import {ShieldCheck,ShieldAlert} from "lucide-react";
import {SensitiveActionDialog,type StepUpCredentials} from "@/components/design-system/SensitiveActionDialog";
import {api,ApiError} from "@/lib/api/client";

type Quote={
  verified:true;provider:"cloudflare-registrar"|"resellerclub";domain:string;
  availability:{name:string;registrable:boolean;tier?:string;currency?:string;
   registration_cost?:string;renewal_cost?:string;transfer_cost?:string;reason?:string};
  supplier_price_only:true;quote_is_retail_offer:false;checkout_enabled:false;
  registration_enabled:false;execution_enabled:false;checked_at:string;expires_at:string;
  supplier_quote?:string|null;
};

export function RegistrarQuotePanel({connectionId,publication}:{connectionId:string;publication?:{
 tld:string;revision:number;published:boolean;prices?:{registration:string;renewal:string;transfer:string};fx?:string;fxCurrency?:string;onChanged:()=>void;
}}){
 const [working,setWorking]=useState(false);
 const [result,setResult]=useState<Quote|null>(null);
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");
 const [pricingMode,setPricingMode]=useState(publication?.prices?"fixed":"markup");
 const [globalMarkup,setGlobalMarkup]=useState("");
 const [values,setValues]=useState({registration:"",renewal:"",transfer:""});
 const [fx,setFx]=useState("");
 const [pending,setPending]=useState<{action:"check";domain:string}|{action:"publish"|"unpublish"}|null>(null);
 const operations:("registration"|"renewal"|"transfer")[]=result?.availability.transfer_cost?["registration","renewal","transfer"]:["registration","renewal"];
 function converted(operation:"registration"|"renewal"|"transfer"){
  const amount=Number(result?.availability[operation==="registration"?"registration_cost":operation==="renewal"?"renewal_cost":"transfer_cost"]);
  const exchange=result?.availability.currency==="NGN"?1:Number(fx);
  return Number.isFinite(amount)&&amount>0&&exchange>0?amount*exchange:null;
 }
 function preview(operation:"registration"|"renewal"|"transfer"){
  const cost=converted(operation),input=Number(values[operation]);
  if(cost===null||!values[operation].trim()||!Number.isFinite(input)||input<0)return null;
  return pricingMode==="fixed"?input:pricingMode==="fixed_markup"?cost+input:cost*(1+input/100);
 }
 function check(event:FormEvent<HTMLFormElement>){
  event.preventDefault();if(working)return;
  const domain=publication?.tld??String(new FormData(event.currentTarget).get("domain")||"").trim().toLowerCase();
  
  setError("");setPending({action:"check",domain});
 }
 function publish(event:FormEvent<HTMLFormElement>){
  event.preventDefault();if(!publication||working)return;
  const action=(event.nativeEvent as SubmitEvent).submitter?.getAttribute("value")==="unpublish"?"unpublish":"publish";
  setError("");setPending({action});
 }
 async function run(auth:StepUpCredentials){
  if(!pending||working)return;
  setWorking(true);setError("");setNotice("");
  try{
   if(pending.action==="check"){
    const domain=pending.domain;
    const response=await api.post<Quote>("/providers/connections/"+encodeURIComponent(connectionId)+"/registrar-quote/",{domain,...auth});
    if(response.verified!==true||(publication?!response.domain.endsWith(publication.tld):response.domain!==domain)||response.checkout_enabled!==false||response.registration_enabled!==false||response.execution_enabled!==false||response.quote_is_retail_offer!==false||response.supplier_price_only!==true||response.availability?.name!==response.domain||typeof response.availability.registrable!=="boolean")throw Error("Unexpected registrar response");
    setResult(response);setValues(publication?.prices??{registration:"",renewal:"",transfer:""});setFx(response.availability.currency===publication?.fxCurrency?publication?.fx??"":"");
   }else if(publication){
    const pricing=pending.action==="publish"?{supplier_quote:result?.supplier_quote,pricing_mode:pricingMode,registration:values.registration,renewal:values.renewal,...(result?.availability.transfer_cost?{transfer:values.transfer}:{}),ngn_per_supplier_unit:fx}:{};
    await api.post("/domains/admin/tld-price-cards/publication/",{action:pending.action,tld:publication.tld,expected_revision:publication.revision,...auth,...pricing});
    setResult(null);setNotice(pending.action==="publish"?"Domain route published.":"Domain route unpublished.");publication.onChanged();
   }
   setPending(null);
  }catch(error){setError(error instanceof ApiError&&[400,403,404,409,429].includes(error.status)?error.message:"Unable to complete the registrar action. Check credentials and try again.");}
  finally{setWorking(false);}
 }
 const inputStyle="min-h-11 w-full rounded-lg border border-console-line bg-white px-3 text-sm text-console-ink focus-visible:outline-2 focus-visible:outline-console-primary";
 return <section aria-label="Live registrar price check" className="mt-3 space-y-3 rounded-xl border border-console-line bg-white p-3">
  <div className="flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-console-primary" aria-hidden="true"/><h4 className="text-sm font-medium">Live domain availability and supplier quote</h4></div>
  <p className="text-xs leading-5 text-console-muted">
   Retrieve current supplier costs before publishing your retail prices.
  </p>
  <form onSubmit={check} className="space-y-3" autoComplete="off">
   {publication?<p className="text-xs text-console-muted">Check current standard pricing for {publication.tld}. No domain will be purchased.</p>:<label className="block text-xs">Domain to check
    <input type="text" name="domain" required maxLength={253} placeholder="candidate-example.com" spellCheck={false} autoCapitalize="off" autoComplete="off" className={inputStyle}/>
   </label>}
   <button type="submit" disabled={working} className="min-h-11 w-full rounded-lg bg-console-primary px-3 py-2 text-xs font-medium text-white disabled:opacity-50">
    {working?"Checking supplier…":"Check supplier price"}
   </button>
  </form>
  {result?<div role="status" className="space-y-1 rounded-lg bg-slate-50 p-3 text-xs">
   <p className="font-medium">{publication?publication.tld:result.domain}: {result.availability.registrable?"Standard supplier quote retrieved":"Supplier quote unavailable"}</p>
   {result.availability.registrable?<div className="grid gap-2 sm:grid-cols-3">{operations.map(operation=><div key={operation} className="rounded-lg border border-console-line bg-white p-3"><p className="capitalize text-console-muted">{operation}</p><p className="mt-1 text-base font-medium">{result.availability.currency} {result.availability[operation==="registration"?"registration_cost":operation==="renewal"?"renewal_cost":"transfer_cost"]}</p></div>)}</div>
   :<p>Provider reason: {result.availability.reason||"Not available"}</p>}
   <p className="text-console-muted">Quote valid for five minutes.</p>
  </div>:null}
  {publication&&(result?.supplier_quote||publication.published)?<form onSubmit={publish} className="space-y-3 border-t border-console-line pt-3">
   <h5 className="text-sm font-medium">Publish {publication.tld} retail pricing</h5>
   {result?.supplier_quote?<>
    <label className="block text-xs">Pricing method<select value={pricingMode} onChange={e=>setPricingMode(e.target.value)} className={inputStyle}>
     <option value="fixed">Fixed NGN total</option><option value="markup">Percentage markup</option><option value="fixed_markup">Fixed NGN markup</option>
    </select></label>
    {result.availability.currency!=="NGN"?<label className="block text-xs">NGN per {result.availability.currency}
     <input name="fx" value={fx} onChange={e=>setFx(e.target.value)} inputMode="decimal" placeholder="0.00" required className={inputStyle}/>
    </label>:null}
    {pricingMode!=="fixed"?<div className="flex flex-wrap items-end gap-2 rounded-xl bg-blue-50 p-3"><label className="min-w-0 flex-1 text-xs">Apply common {pricingMode==="markup"?"percentage":"NGN amount"}<input value={globalMarkup} onChange={e=>setGlobalMarkup(e.target.value)} inputMode="decimal" placeholder="0.00" className={inputStyle}/></label><button type="button" onClick={()=>setValues({registration:globalMarkup,renewal:globalMarkup,transfer:globalMarkup})} className="min-h-11 rounded-lg bg-white px-3 text-xs font-medium text-console-primary">Apply to all operations</button></div>:null}
    <div className="grid gap-3 sm:grid-cols-2">{operations.map(operation=><label key={operation} className="block rounded-xl border border-console-line p-3 text-xs capitalize">
     {operation} {pricingMode==="fixed"?"(NGN total)":pricingMode==="markup"?"(markup %)":"(NGN markup)"}
     <input name={operation} value={values[operation]} onChange={e=>setValues(old=>({...old,[operation]:e.target.value}))} inputMode="decimal" placeholder="0.00" required className={inputStyle}/>
     <span className="mt-2 block text-console-muted">Converted cost: {converted(operation)?.toFixed(2)??"—"} NGN</span>
     <span className="block font-medium">Retail preview: {preview(operation)?.toFixed(2)??"—"} NGN</span>
    </label>)}</div>
    <p className="text-xs text-console-muted">Preview only; the server calculates final amounts and rejects stale quotes or amounts below wholesale cost.</p>
   </>:null}
   {result?.supplier_quote?<button type="submit" value="publish" disabled={working} className="mr-3 text-sm font-medium text-console-primary">Publish price and provider</button>:null}
   {publication.published?<button type="submit" value="unpublish" formNoValidate disabled={working} className="text-sm font-medium text-rose-700">Unpublish extension</button>:null}
  </form>:null}
  {notice?<p role="status" className="text-xs text-emerald-700">{notice}</p>:null}
  {error?<p role="alert" className="flex gap-2 text-xs text-rose-700"><ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true"/>{error}</p>:null}
  <SensitiveActionDialog open={!!pending} title={pending?.action==="check"?"Verify supplier quote":pending?.action==="unpublish"?"Unpublish extension":"Publish prices"} busy={working} error={error} onClose={()=>setPending(null)} onConfirm={auth=>void run(auth)}/>
 </section>;
}
