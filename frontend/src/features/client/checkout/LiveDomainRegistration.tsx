"use client";
import {useState,useRef} from "react";
import {useRouter} from "next/navigation";
import {CommerceCheckoutFrame,CommercePanel,CheckoutColumns,CheckoutSummary,CheckoutConsent,CartItem,primary,secondary} from "@/components/shared-commerce/CommerceUI";
import type {CartView} from "@/components/shared-commerce/types";
import {formatPlanAmount} from "../data/client-order-data";
import {invoiceCheckoutHref} from "../components/commerce/invoice-links";
import {NameserverChoice,nameserverSelection,type NameserverOptions} from "./NameserverChoice";
import {removeFromCart} from "./cart-selections";

const endpoint="/api/cloud/domains/live-registration/";
type Readiness={available:boolean;invoice_public_id?:string;registration_terms?:number[];nameserver_options?:NameserverOptions};
type Quote={quote:string;privacy_required?:boolean;domain:string;amount:string;currency:string;years:number};
const validId=(id:unknown):id is string=>typeof id==="string"&&/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(id);
export async function liveRegistrationReadiness(domain:string):Promise<Readiness>{
 const response=await fetch(endpoint+"?domain="+encodeURIComponent(domain),{cache:"no-store",signal:AbortSignal.timeout(15000)});
 if(!response.ok)throw Error("Registration options unavailable");
 const data=await response.json();
 if(typeof data.available!=="boolean"||data.invoice_public_id!==undefined&&!validId(data.invoice_public_id))throw Error("Invalid registration options");
 if(data.registration_terms!==undefined&&(!Array.isArray(data.registration_terms)||data.registration_terms.some((n:unknown)=>typeof n!=="number"||![1,2,3,5,10].includes(n))))throw Error("Invalid registration terms");
 if(data.nameserver_options!==undefined&&(typeof data.nameserver_options.custom!=="boolean"||!Array.isArray(data.nameserver_options.default)||data.nameserver_options.default.some((v:unknown)=>typeof v!=="string")))throw Error("Invalid nameserver options");
 return data;
}
async function submit<T>(body:Record<string,unknown>):Promise<T>{
 const response=await fetch(endpoint,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body),cache:"no-store"});
 if(!response.ok)throw Error("Registration could not be confirmed. Check your invoice before retrying.");
 return response.json();
}
export function LiveDomainRegistration({domain,existingInvoice,registrationTerms=[1],nameserverOptions}:{domain:string;existingInvoice?:string;registrationTerms?:number[];nameserverOptions?:NameserverOptions}){
 const router=useRouter(),running=useRef(false);
 const [quote,setQuote]=useState<Quote>(),[busy,setBusy]=useState(false),[error,setError]=useState(""),[consent,setConsent]=useState(false),[privacy,setPrivacy]=useState(false);
 const [nameservers,setNameservers]=useState<string>();
 const [years,setYears]=useState(1);
 const [operation,setOperation]=useState<"register"|"transfer">("register"),[authCode,setAuthCode]=useState("");
 const [contact,setContact]=useState({name:"",phone:"",street:"",city:"",state:"",country_code:"NG",postal_code:""});
 async function run(action:"quote"|"accept"){
  if(running.current)return;running.current=true;setBusy(true);setError("");
  try{
   if(action==="quote"){
    const result=await submit<Quote>({domain,operation,years,...(nameservers!==undefined?{nameservers:nameserverSelection(nameservers)}:{})});
    if(result.domain!==domain||result.currency!=="NGN"||result.years!==years||!/^\d+(?:\.\d{1,2})?$/.test(result.amount)||Number(result.amount)<=0||typeof result.quote!=="string")throw Error("Invalid quote");
    setPrivacy(false);setConsent(false);setQuote(result);
   }else if(quote&&consent&&(!quote.privacy_required||privacy)){
    const result=await submit<{invoice_public_id:string;domain:string}>({quote:quote.quote,contact,consent:true,...(privacy?{privacy:true}:{}),...(operation==="transfer"?{auth_code:authCode}:{})});
    if(!validId(result.invoice_public_id)||result.domain!==domain)throw Error("Invoice mismatch");
    setAuthCode("");
    try{await removeFromCart("domain:"+domain);}catch{/* Accepted invoice is preserved. */}
    router.replace(invoiceCheckoutHref(result.invoice_public_id));
   }
  }catch{setError("Registration could not be confirmed. Check your existing invoices before retrying.");}
  finally{running.current=false;setBusy(false);}
 }
 const amount=quote?formatPlanAmount(Number(quote.amount),"NGN"):"Awaiting quote";
 const line={id:"domain:"+domain,kind:"domain" as const,name:domain,description:"Live domain registration",period:years===1?"1 year":years+" years",priceLabel:amount,domain};
 const cart:CartView={lines:[line],subtotal:amount,tax:quote?formatPlanAmount(0,"NGN"):"—",total:amount,busy,error,checkoutAllowed:false};
 return <CommerceCheckoutFrame stage={1} title="Domain registration" back={()=>router.push("/client/order/checkout?view=cart")} backLabel="Back to cart">
  {existingInvoice&&validId(existingInvoice)?<CommercePanel><p>An existing registration invoice is available. Continue it instead of creating another order.</p><button type="button" className={primary+" mt-3"} onClick={()=>router.push(invoiceCheckoutHref(existingInvoice))}>Continue invoice</button></CommercePanel>:<CheckoutColumns summary={<CheckoutSummary cart={cart}>
   <label className="block text-sm">Domain operation<select value={operation} disabled={busy} onChange={e=>{setOperation(e.target.value as "register"|"transfer");setQuote(undefined);setYears(1);setAuthCode("");setConsent(false)}} className="block w-full rounded border p-2"><option value="register">Register new domain</option><option value="transfer">Transfer existing domain</option></select></label>{operation==="register"&&registrationTerms.length>1?<label className="block text-sm">Registration period<select className="block w-full rounded border p-2" value={years} disabled={busy} onChange={e=>{setYears(Number(e.target.value));setQuote(undefined);setConsent(false)}}>{registrationTerms.map(n=><option key={n} value={n}>{n} {n===1?"year":"years"}</option>)}</select></label>:null}<p className="text-sm">Real payment is required. The registrar must confirm fulfillment after payment. Contact information is shared with the registrar under its registration agreement.</p>
   {!quote?<button type="button" disabled={busy} className={primary+" w-full"} onClick={()=>void run("quote")}>Check availability and price</button>:<>{quote.privacy_required?<label className="flex items-start gap-2 break-words text-sm"><input className="mt-1" type="checkbox" disabled={busy} checked={privacy} onChange={event=>setPrivacy(event.target.checked)}/><span>I authorize WHOIS privacy for {domain}.</span></label>:null}<CheckoutConsent checked={consent} onChange={setConsent} disabled={busy}/><button type="submit" form="live-domain-contact" disabled={!consent||busy||Boolean(quote.privacy_required&&!privacy)} className={primary+" w-full"}>Create invoice</button><button type="button" disabled={busy} className={secondary+" w-full"} onClick={()=>void run("quote")}>Refresh quote</button></>}
   {error&&<p role="alert" className="text-sm text-red-700">{error}</p>}
  </CheckoutSummary>}>
   <CartItem line={line} readOnly remove={()=>{}} configure={()=>{}}/>
   <CommercePanel><NameserverChoice domain={domain} options={nameserverOptions} value={nameservers} disabled={busy} onChange={value=>{setNameservers(value);setQuote(undefined);setConsent(false)}}/></CommercePanel>
   {quote&&<CommercePanel><form id="live-domain-contact" onSubmit={e=>{e.preventDefault();void run("accept");}} className="grid gap-3 sm:grid-cols-2"><h2 className="font-medium sm:col-span-2">Registrant details</h2><p className="text-sm sm:col-span-2">Your verified account email will be supplied to the registrar. Enter the actual domain holder's details.</p>
    {([["name","Full legal name"],["phone","Phone (e.g. +234.8012345678)"],["street","Street address"],["city","City"],["state","State"],["country_code","Two-letter country code"],["postal_code","Postal code"]] as const).map(([key,label])=><label key={key} className="block text-sm">{label}<input required maxLength={key==="country_code"?2:200} value={contact[key]} onChange={e=>setContact(old=>({...old,[key]:key==="country_code"?e.target.value.toUpperCase():e.target.value}))} disabled={busy} className="mt-1 min-h-11 w-full rounded-lg border border-slate-300 px-3"/></label>)}
    {operation==="transfer"?<label className="block text-sm sm:col-span-2">Transfer authorization code<input type="password" autoComplete="off" required value={authCode} onChange={e=>setAuthCode(e.target.value)} className="mt-1 min-h-11 w-full rounded-lg border px-3"/></label>:null}
   </form></CommercePanel>}
  </CheckoutColumns>}
 </CommerceCheckoutFrame>;
}
