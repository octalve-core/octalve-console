"use client";
import {useState,type FormEvent} from "react";
import {api} from "@/lib/api/client";
import {CredentialInput,AuthenticatorInput} from "@/components/design-system/CredentialFields";
import type {DraftConnection} from "./connection-readback";

type Quote = {sku:string;region:string;currency:string;monthly:string;specs:{vcpu:number;ram_mb:number;disk_gb:number}};
const field="mt-1 min-h-11 w-full rounded-lg border border-console-line bg-white px-3 text-sm";
const hints:Record<string,string[]>={digitalocean:["s-1vcpu-1gb","fra1"],hetzner:["cx33","fsn1"],vultr:["vc2-1c-1gb","fra"]};

export function ComputeInventory({connection}:{connection:DraftConnection}){
 const [mode,setMode]=useState<"plan"|"server">("plan");
 const [quote,setQuote]=useState<Quote>();
 const [working,setWorking]=useState(false),[message,setMessage]=useState("");
 const [plan,location]=hints[connection.adapter_key];
 async function submit(event:FormEvent<HTMLFormElement>){
  event.preventDefault();
  if(working)return;
  const form=event.currentTarget,values=new FormData(form);
  const read=(key:string)=>String(values.get(key)??"").trim();
  const body={confirm_password:String(values.get("password")??""),totp_code:read("totp"),
   ...(mode==="server"?{service:read("service")}:quote?
   {sku:quote.sku,region:quote.region,currency:quote.currency,fx:quote.currency==="NGN"?"1":read("rate")}:
   {sku:read("sku"),region:read("region")})};
  form.reset();setWorking(true);setMessage("");
  try{
   const result=await api.post<Quote&{package?:string;costs?:Record<string,string>;service?:string}>(
    "/providers/connections/"+encodeURIComponent(connection.id)+"/compute/",body);
   if(result.service)setMessage(result.service+" reauthorized.");
   else if(result.package){
    setQuote(undefined);setMessage(result.package+" imported. Monthly cost ₦"+result.costs?.["1mo"]+". Set retail prices in Commerce → Catalogue.");
   }else setQuote(result);
  }catch{setMessage("Unable to verify this selection. Check the account, permissions and supplier details.");}
  finally{setWorking(false);}
 }
 return <section className="space-y-3 rounded-xl border border-console-line bg-white p-4 text-sm">
  <div className="flex flex-wrap items-center justify-between gap-2">
   <h4 className="font-medium">{mode==="plan"?"Ubuntu 24.04 VPS":"Reauthorize a server"}</h4>
   <button type="button" disabled={working} onClick={()=>{setMode(mode==="plan"?"server":"plan");setQuote(undefined);setMessage("");}}
    className="min-h-10 text-xs text-console-primary">{mode==="plan"?"Rotated a key?":"Import a plan"}</button>
  </div>
  <form key={mode+(quote?"rate":"read")} onSubmit={submit} className="space-y-3">
   {mode==="server"?<label className="block">Service reference<input className={field} name="service" placeholder="OC-SVC-…" required/></label>
   :quote?<><div className="rounded-lg bg-slate-50 p-3">
    <div className="flex items-center justify-between"><span>{quote.sku} · {quote.region}</span>
     <button type="button" disabled={working} className="text-console-primary" onClick={()=>setQuote(undefined)}>Change</button></div>
    <p className="my-2 text-console-muted">{quote.specs.vcpu} vCPU · {quote.specs.ram_mb} MB memory · {quote.specs.disk_gb} GB disk</p>
    <p className="font-medium">{quote.currency} {quote.monthly} per month</p>
    </div>
    {quote.currency!=="NGN"?<label className="block">Naira per {quote.currency}<input name="rate" className={field} type="number" step="0.000001" min="0.000001" required/></label>:null}
    <p className="text-xs leading-5 text-console-muted">Import authorizes paid orders and billing-related power changes for this package once published. Powering off a server does not stop supplier charges.</p></>
   :<div className="grid gap-3 sm:grid-cols-2">
    <label>Supplier plan ID<input name="sku" placeholder={plan} required className={field}/></label>
    <label>Region code<input name="region" placeholder={location} required className={field}/></label>
   </div>}
   <CredentialInput label="Current password" name="password" autoComplete="current-password" required className={field}/>
   <AuthenticatorInput name="totp" label="Fresh authenticator code"/>
   <button disabled={working} className="min-h-11 w-full rounded-lg bg-console-primary px-4 font-medium text-white disabled:opacity-50">
    {working?"Checking…":mode==="server"?"Verify existing server":quote?"Authorize and import":"Check supplier price"}</button>
  </form>
  {message?<p role="status" className="break-words text-sm">{message}</p>:null}
 </section>
}
