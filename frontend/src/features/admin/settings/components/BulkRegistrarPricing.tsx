"use client";
import {useEffect,useState,type FormEvent} from "react";
import {api} from "@/lib/api/client";
import type {MarkupRule} from "../../catalog/GlobalMarkupRule";
import {SensitiveActionDialog,type StepUpCredentials} from "@/components/design-system/SensitiveActionDialog";
type Card={tld:string;revision:number};
const field="mt-1 min-h-10 w-full rounded-lg border border-console-line bg-white px-3 py-2 text-sm";
export function BulkRegistrarPricing({registrarId,adapter,cards,onImported}:{registrarId:string;adapter?:string;cards:Card[];onImported:()=>void}){
 const [rule,setRule]=useState<MarkupRule|null>(null),[busy,setBusy]=useState(false),[currency,setCurrency]=useState("USD"),[fx,setFx]=useState(""),[samples,setSamples]=useState(""),[message,setMessage]=useState(""),[error,setError]=useState(""),[confirm,setConfirm]=useState(false);
 useEffect(()=>{void api.get<MarkupRule>("/domains/admin/markup/domains/").then(setRule).catch(()=>setMessage("Markup rule unavailable."))},[]);
 function prepare(e:FormEvent<HTMLFormElement>){e.preventDefault();if(!registrarId||!rule||busy)return;const names=samples.trim().split(/[\s,]+/).filter(Boolean);if(names.length<1||names.length>3){setMessage("Enter one to three extensions.");return}setError("");setConfirm(true);}
 async function submit(auth:StepUpCredentials){if(!registrarId||!rule||busy)return;setBusy(true);setError("");setMessage("");
  const items=samples.trim().split(/[\s,]+/).filter(Boolean).map(domain=>({domain:domain.toLowerCase(),expected_revision:cards.find(c=>c.tld==="."+domain.split(".").at(-1)?.toLowerCase())?.revision??0}));
  try{await api.post("/domains/admin/tld-price-cards/import/",{connection_id:registrarId,samples:items,policy_revision:rule.revision,supplier_currency:currency,ngn_per_supplier_unit:currency==="NGN"?"1":fx,...auth});setConfirm(false);setMessage("Supplier costs and retail drafts imported into the pricing table.");onImported();}
  catch(e){setError(e instanceof Error?e.message:"Import failed. No drafts changed.");}finally{setBusy(false);}
 }
 return <section className="space-y-3"><h3 className="text-sm font-semibold">Import supplier costs</h3><p className="text-xs text-console-muted">{adapter==="namecheap"?"Enter up to three standard extensions (e.g. .com).":"Enter up to three available standard domains, one per extension."} Your saved markup is applied to the imported cost.</p>
  <form onSubmit={prepare} autoComplete="off" className="space-y-3"><label className="block text-xs">{adapter==="namecheap"?"Extensions":"Sample domain names"}<textarea className={field} value={samples} onChange={e=>setSamples(e.target.value)} rows={2} placeholder={adapter==="namecheap"?".com\n.net":"One available domain per line"} required/></label><div className="grid gap-3 sm:grid-cols-2"><label className="text-xs">Supplier currency<input className={field} required maxLength={3} value={currency} onChange={e=>setCurrency(e.target.value.toUpperCase())}/></label>{currency!=="NGN"?<label className="text-xs">NGN per supplier currency unit<input className={field} required type="number" min=".01" step=".01" autoComplete="off" value={fx} onChange={e=>setFx(e.target.value)}/></label>:null}</div><button type="submit" disabled={busy||!registrarId||!rule} className="min-h-10 rounded-lg bg-console-primary px-4 text-sm font-medium text-white disabled:opacity-50">Import prices</button></form>
  {message?<p role="status" className="text-xs text-console-muted">{message}</p>:null}
  <SensitiveActionDialog open={confirm} title="Import supplier pricing" busy={busy} error={error} onClose={()=>setConfirm(false)} onConfirm={auth=>void submit(auth)}/>
 </section>;
}
