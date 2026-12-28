"use client";
import {useEffect,useState,type FormEvent} from "react";
import {api} from "@/lib/api/client";
import type {MarkupRule} from "../../catalog/GlobalMarkupRule";
import {SensitiveActionDialog,type StepUpCredentials} from "@/components/design-system/SensitiveActionDialog";
type Card={tld:string;revision:number};
type Preview={supplier_currency:string;retail_currency:"NGN";checked_at:string;results:{tld:string;costs:Record<string,string>}[];quote:string;published:false;catalogue_remaining?:number;existing_skipped?:number};
const field="mt-1 min-h-10 w-full rounded-lg border border-console-line bg-white px-3 py-2 text-sm";
const primary="min-h-10 rounded-lg bg-console-primary px-4 text-sm font-medium text-white disabled:opacity-50";
export function BulkRegistrarPricing({registrarId,cards,onImported,single=false,existingTld,preservePrices=false,initialFx,allowCatalogue=false}:{registrarId:string;cards:Card[];onImported:(tlds:string[],publicationQuote?:string)=>void;single?:boolean;existingTld?:string;preservePrices?:boolean;initialFx?:{currency:string;rate:string};allowCatalogue?:boolean}){
 const [all,setAll]=useState(false);
 const [rule,setRule]=useState<MarkupRule|null>(null),[busy,setBusy]=useState(false),[fx,setFx]=useState(""),[samples,setSamples]=useState(existingTld??""),[message,setMessage]=useState(""),[error,setError]=useState(""),[confirm,setConfirm]=useState<"preview"|"commit"|null>(null),[preview,setPreview]=useState<Preview|null>(null);
 useEffect(()=>{void api.get<MarkupRule>("/domains/admin/markup/domains/").then(setRule).catch(()=>setMessage("Markup rule unavailable."))},[]);
 useEffect(()=>{setPreview(null);setFx("");setMessage("");setError("");},[registrarId]);
 function prepare(e:FormEvent<HTMLFormElement>){e.preventDefault();if(!registrarId||!rule||busy)return;
  if(preview){setError("");setConfirm("commit");return;}
  if(all&&allowCatalogue){setError("");setConfirm("preview");return;}
  const names=samples.trim().split(/[\s,]+/).filter(Boolean);
  if(names.length<1||names.length>(single?1:3)||names.some(n=>!/^\.[a-z0-9-]+(?:\.[a-z0-9-]+){0,2}$/i.test(n))){setMessage(single?"Enter one standard extension, such as .com.":"Enter one to three standard extensions, such as .com.");return;}
  if(single&&!existingTld&&cards.some(c=>c.tld===names[0].toLowerCase())){setMessage("This extension already exists. Open its editor to update it.");return;}
  setError("");setConfirm("preview");
 }
 async function submit(auth:StepUpCredentials){if(!registrarId||!rule||busy||!confirm)return;setBusy(true);setError("");setMessage("");
  try{
   if(confirm==="preview"){
    const items=samples.trim().split(/[\s,]+/).filter(Boolean).map(value=>value.toLowerCase()).map(domain=>({domain,expected_revision:cards.find(c=>c.tld===domain)?.revision??0}));
    const result=await api.post<Preview>("/domains/admin/tld-price-cards/import/",all&&allowCatalogue?{action:"catalogue",connection_id:registrarId,policy_revision:rule.revision,...auth}:{action:"preview",connection_id:registrarId,samples:items,policy_revision:rule.revision,...(preservePrices?{preserve_prices:true}:{}),...auth});
    if(result.published!==false||!result.quote||result.retail_currency!=="NGN"||!Array.isArray(result.results)||!/^[A-Z]{3}$/.test(result.supplier_currency))throw Error("Invalid pricing response.");
    setPreview(result);setFx(result.supplier_currency==="NGN"?"1":result.supplier_currency===initialFx?.currency?initialFx.rate:"");
   }else if(preview){
    const saved=await api.post<{results:Card[];published:false;publication_quote?:string|null}>("/domains/admin/tld-price-cards/import/",{action:"commit",quote:preview.quote,ngn_per_supplier_unit:preview.supplier_currency==="NGN"?"1":fx,...auth});
    if(saved.published!==false||!Array.isArray(saved.results))throw Error("Unexpected save response.");
    setPreview(null);setFx("");setSamples(existingTld??"");setMessage(saved.results.length+" pricing drafts imported.");onImported(saved.results.map(c=>c.tld),saved.publication_quote??undefined);
   }
   setConfirm(null);
  }catch(e){setError(e instanceof Error?e.message:"Could not retrieve or save supplier prices.");}finally{setBusy(false);}
 }
 return <section className="space-y-3">
  <form onSubmit={prepare} autoComplete="off" className="space-y-3">
   {!preview&&allowCatalogue?<label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={all} onChange={e=>setAll(e.target.checked)}/> Import all new Namecheap extensions (up to 500)</label>:null}
   {!preview?all&&allowCatalogue?<p className="text-xs text-console-muted">Existing price cards are not overwritten. Imported extensions remain unpublished.</p>:<label className="block text-sm">{single?"Extension":"Extensions"}<textarea className={field} value={samples} readOnly={!!existingTld} onChange={e=>setSamples(e.target.value)} rows={single?1:2} placeholder={single?".com":".com\n.net"} required/></label>:<>
    <div className="grid gap-3 sm:grid-cols-2"><div className="rounded-lg border border-console-line bg-slate-50 p-3"><p className="text-xs text-console-muted">Supplier currency</p><p className="font-medium">{preview.supplier_currency} · Detected</p></div><div className="rounded-lg border border-console-line bg-slate-50 p-3"><p className="text-xs text-console-muted">Retail currency</p><p className="font-medium">NGN · Nigerian naira</p></div></div>
    {preview.catalogue_remaining!==undefined?<p className="text-sm text-console-muted">{preview.results.length} new extensions · {preview.existing_skipped??0} existing skipped{preview.catalogue_remaining?" · "+preview.catalogue_remaining+" remaining for the next import":""}</p>:null}
    <div className="max-h-80 overflow-auto rounded-lg border border-console-line"><table className="w-full min-w-[420px] text-left text-sm"><thead className="bg-slate-50 text-console-muted"><tr>{["Extension","Registration","Renewal","Transfer"].map(h=><th key={h} className="p-3 font-medium">{h}</th>)}</tr></thead><tbody>{preview.results.map(row=><tr key={row.tld} className="border-t border-console-line"><td className="p-3 font-medium">{row.tld}</td>{["registration","renewal","transfer"].map(op=><td key={op} className="p-3 tabular-nums">{row.costs[op]?preview.supplier_currency+" "+row.costs[op]:"—"}</td>)}</tr>)}</tbody></table></div>
    {preview.supplier_currency!=="NGN"?<label className="block text-sm">NGN per 1 {preview.supplier_currency}<input className={field} required type="number" min=".01" max="99999999.99" step=".01" autoComplete="off" value={fx} onChange={e=>setFx(e.target.value)} placeholder="Enter exchange rate"/></label>:null}
    <p className="text-xs text-console-muted">{preservePrices?"Your saved retail prices will not change.":"Saved markup applies automatically."} Quote valid for five minutes.</p>
   </>}
   <div className="flex flex-wrap gap-2"><button type="submit" disabled={busy||!registrarId||!rule} className={primary}>{preview?(preservePrices?"Confirm supplier costs":"Import and calculate prices"):"Check supplier prices"}</button>{preview?<button type="button" disabled={busy} onClick={()=>{setPreview(null);setFx("");}} className="min-h-10 rounded-lg border border-console-line px-3 text-sm">Start again</button>:null}</div>
  </form>
  {message?<p role="status" className="text-xs text-console-muted">{message}</p>:null}
  <SensitiveActionDialog open={!!confirm} title={confirm==="preview"?"Retrieve supplier prices":"Import supplier pricing"} busy={busy} error={error} onClose={()=>setConfirm(null)} onConfirm={auth=>void submit(auth)}/>
 </section>;
}
