"use client";
import {useEffect,useState,type FormEvent} from "react";
import {api} from "@/lib/api/client";
import {SensitiveActionDialog,type StepUpCredentials} from "@/components/design-system/SensitiveActionDialog";

export type MarkupRule={revision:number;mode:"percent"|"fixed";amount:string;currency:string};
const field="mt-1 min-h-10 w-full rounded-lg border border-console-line bg-white px-3 py-2 text-sm";
export function GlobalMarkupRule({scope,onRule}:{scope:"domains"|"hosting";onRule:(rule:MarkupRule)=>void}){
 const [rule,setRule]=useState<MarkupRule|null>(null),[busy,setBusy]=useState(false),[message,setMessage]=useState(""),[confirm,setConfirm]=useState(false),[error,setError]=useState("");
 useEffect(()=>{let active=true;void api.get<MarkupRule>("/domains/admin/markup/"+scope+"/").then(r=>{if(active){setRule(r);onRule(r)}}).catch(()=>{if(active)setMessage("Could not load global markup.")});return()=>{active=false};
 // eslint-disable-next-line react-hooks/exhaustive-deps
 },[scope]);
 function prepare(e:FormEvent<HTMLFormElement>){e.preventDefault();setError("");setConfirm(true);}
 async function save(auth:StepUpCredentials){if(!rule||busy)return;setBusy(true);setError("");setMessage("");
  try{const saved=await api.post<MarkupRule>("/domains/admin/markup/"+scope+"/",{mode:rule.mode,amount:rule.amount,currency:rule.currency,expected_revision:rule.revision,...auth});setRule(saved);onRule(saved);setConfirm(false);setMessage("Default saved. Published prices remain unchanged.");}
  catch(e){setError(e instanceof Error?e.message:"Could not save the rule.");}finally{setBusy(false);}
 }
 return <section className="space-y-3"><h3 className="text-sm font-semibold">Global {scope==="domains"?"domain":"hosting"} markup</h3>
  {rule?<form onSubmit={prepare} className="flex flex-wrap items-end gap-3">
   <label className="min-w-36 flex-1 text-xs">Method<select className={field} value={rule.mode} onChange={e=>setRule({...rule,mode:e.target.value==="fixed"?"fixed":"percent"})}><option value="percent">Percentage</option><option value="fixed">Fixed amount</option></select></label>
   <label className="min-w-28 flex-1 text-xs">Markup {rule.mode==="percent"?"(%)":"("+rule.currency+")"}<input className={field} required type="number" min="0" max="99999999.99" step=".01" value={rule.amount} onChange={e=>setRule({...rule,amount:e.target.value})}/></label>
   {scope==="hosting"?<label className="text-xs">Currency<input className={field} required maxLength={3} value={rule.currency} onChange={e=>setRule({...rule,currency:e.target.value.toUpperCase()})}/></label>:null}
   <button type="submit" disabled={busy} className="min-h-10 rounded-lg bg-console-primary px-4 text-sm font-medium text-white disabled:opacity-50">Save default</button>
  </form>:null}
  {message?<p role="status" className="text-xs text-console-muted">{message}</p>:null}
  <SensitiveActionDialog open={confirm} title="Save markup rule" busy={busy} error={error} onClose={()=>setConfirm(false)} onConfirm={auth=>void save(auth)}/>
 </section>;
}
