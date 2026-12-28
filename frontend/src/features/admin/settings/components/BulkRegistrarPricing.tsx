"use client";
import {useState,type FormEvent} from "react";
import {api} from "@/lib/api/client";
import {GlobalMarkupRule,type MarkupRule} from "../../catalog/GlobalMarkupRule";
type Card={tld:string;revision:number};
type Imported={tld:string;registration:Record<string,string|null>;renewal:Record<string,string|null>;transfer_price:string;supplier_import:{supplier_currency:string;costs:Record<string,string>}};
const field="mt-1 min-h-10 w-full rounded-lg border border-console-line bg-white px-3 py-2 text-sm";
export function BulkRegistrarPricing({registrarId,cards,onImported}:{registrarId:string;cards:Card[];onImported:()=>void}){
 const [rule,setRule]=useState<MarkupRule|null>(null);
 const [busy,setBusy]=useState(false);
 const [currency,setCurrency]=useState("USD");
 const [message,setMessage]=useState("");
 const [results,setResults]=useState<Imported[]>([]);
 async function submit(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(!registrarId||!rule||busy)return;
  const form=e.currentTarget,data=new FormData(form);
  const samples=String(data.get("samples")||"").trim().split(/[\s,]+/).filter(Boolean).map(domain=>{
   const tld="."+domain.split(".").at(-1);return {domain,expected_revision:cards.find(c=>c.tld===tld)?.revision??0}
  });
  if(samples.length<1||samples.length>3){setMessage("Enter one to three available standard names.");return}
  setBusy(true);setMessage("");setResults([]);
  try{
   const imported=await api.post<{results:Imported[];published:false}>("/domains/admin/tld-price-cards/import/",{
    connection_id:registrarId,samples,policy_revision:rule.revision,supplier_currency:currency,
    ngn_per_supplier_unit:currency==="NGN"?"1":String(data.get("fx")||""),confirm_password:String(data.get("confirm_password")||""),totp_code:String(data.get("totp_code")||"")
   });
   setResults(imported.results);setMessage("Supplier costs and retail drafts imported. Published prices were not changed.");onImported();
  }catch(error){setMessage(error instanceof Error?error.message:"Import failed. No drafts were changed.")}
  finally{for(const name of ["confirm_password","totp_code"]){const input=form.elements.namedItem(name);if(input instanceof HTMLInputElement)input.value=""}setBusy(false)}
 }
 return <div className="space-y-3">
  <GlobalMarkupRule scope="domains" onRule={setRule}/>
  <div className="rounded-xl border border-console-line bg-white p-4">
   <h3 className="text-sm font-medium">Bulk supplier pricing import</h3>
   <p className="mt-1 text-xs text-console-muted">Select a verified registrar above and enter up to three available, non-premium sample domains (one per extension). Imports wholesale evidence and one-year retail drafts using your saved markup.</p>
   <form onSubmit={submit} autoComplete="off" className="mt-3 space-y-3">
    <label className="block text-xs">Sample names<textarea className={field} name="samples" rows={2} placeholder="One available domain per line" required/></label>
    <div className="grid gap-3 sm:grid-cols-2">
     <label className="text-xs">Supplier currency<input className={field} required maxLength={3} value={currency} onChange={e=>setCurrency(e.target.value.toUpperCase())}/></label>
     {currency!=="NGN"?<label className="text-xs">NGN per supplier currency unit<input className={field} required name="fx" inputMode="decimal"/></label>:null}
     <label className="text-xs">Super Admin password<input className={field} required name="confirm_password" type="password" autoComplete="current-password"/></label>
     <label className="text-xs">Authenticator code<input className={field} required name="totp_code" inputMode="numeric" maxLength={6} pattern="[0-9]{6}" autoComplete="one-time-code"/></label>
    </div>
    <button disabled={busy||!registrarId||!rule} className="min-h-10 rounded-lg bg-console-primary px-4 text-xs font-medium text-white disabled:opacity-50" type="submit">{busy?"Retrieving supplier costs…":"Import price drafts"}</button>
   </form>
   {message?<p role="status" className="mt-3 text-xs text-console-muted">{message}</p>:null}
   {results.length?<div className="mt-3 overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr className="border-b border-console-line"><th className="p-2">Extension</th><th className="p-2">Wholesale register / renew / transfer</th><th className="p-2">Retail register / renew / transfer (NGN)</th></tr></thead><tbody>{results.map(r=><tr key={r.tld} className="border-b border-console-line"><td className="p-2 font-medium">{r.tld}</td><td className="p-2">{r.supplier_import.supplier_currency} {["registration","renewal","transfer"].map(op=>r.supplier_import.costs[op]??"Unavailable").join(" / ")}</td><td className="p-2">{[r.registration["1"],r.renewal["1"],r.supplier_import.costs.transfer?r.transfer_price:"Unavailable"].join(" / ")}</td></tr>)}</tbody></table></div>:null}
  </div>
 </div>
}
