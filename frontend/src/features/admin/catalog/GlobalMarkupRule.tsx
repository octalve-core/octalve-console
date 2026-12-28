"use client";
import {useEffect,useState,type FormEvent} from "react";
import {api} from "@/lib/api/client";

export type MarkupRule={revision:number;mode:"percent"|"fixed";amount:string;currency:string};
const field="mt-1 min-h-10 w-full rounded-lg border border-console-line bg-white px-3 py-2 text-sm";
export function GlobalMarkupRule({scope,onRule}:{scope:"domains"|"hosting";onRule:(rule:MarkupRule)=>void}){
 const [rule,setRule]=useState<MarkupRule|null>(null);
 const [busy,setBusy]=useState(false);
 const [message,setMessage]=useState("");
 useEffect(()=>{
  let active=true;
  void api.get<MarkupRule>("/domains/admin/markup/"+scope+"/").then(r=>{if(active){setRule(r);onRule(r)}}).catch(()=>{if(active)setMessage("Could not load global markup.")});
  return()=>{active=false};
  // Callback is intentionally called only on load and explicit save.
  // eslint-disable-next-line react-hooks/exhaustive-deps
 },[scope]);
 async function save(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(!rule||busy)return;
  const form=e.currentTarget, data=new FormData(form);setBusy(true);setMessage("");
  try{
   const saved=await api.post<MarkupRule>("/domains/admin/markup/"+scope+"/",{
    mode:rule.mode,amount:rule.amount,currency:rule.currency,expected_revision:rule.revision,
    confirm_password:String(data.get("confirm_password")||""),totp_code:String(data.get("totp_code")||"")
   });
   setRule(saved);onRule(saved);setMessage("Default saved. Existing published prices are unchanged.");
  }catch{setMessage("Could not save the rule. Check your credentials and refresh if the revision changed.")}
  finally{for(const name of ["confirm_password","totp_code"]){const input=form.elements.namedItem(name);if(input instanceof HTMLInputElement)input.value=""}setBusy(false)}
 }
 return <details className="rounded-xl border border-console-line bg-white p-4">
  <summary className="cursor-pointer text-sm font-medium text-console-ink">Global {scope==="domains"?"domain":"hosting"} markup</summary>
  {rule?<form onSubmit={save} autoComplete="off" className="mt-3 space-y-3">
   <p className="text-xs text-console-muted">Save a reusable default. Individual prices can still be overridden before publication.</p>
   <div className="grid gap-3 sm:grid-cols-2">
    <label className="text-xs">Method<select className={field} value={rule.mode} onChange={e=>setRule({...rule,mode:e.target.value==="fixed"?"fixed":"percent"})}><option value="percent">Percentage</option><option value="fixed">Fixed amount</option></select></label>
    <label className="text-xs">Markup {rule.mode==="percent"?"(%)":"("+rule.currency+")"}<input className={field} required inputMode="decimal" value={rule.amount} onChange={e=>setRule({...rule,amount:e.target.value})}/></label>
    {scope==="hosting"?<label className="text-xs">Currency<input className={field} required maxLength={3} value={rule.currency} onChange={e=>setRule({...rule,currency:e.target.value.toUpperCase()})}/></label>:null}
    <label className="text-xs">Super Admin password<input className={field} required type="password" name="confirm_password" autoComplete="current-password"/></label>
    <label className="text-xs">Authenticator code<input className={field} required name="totp_code" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="one-time-code"/></label>
   </div>
   <button type="submit" disabled={busy} className="min-h-10 rounded-lg bg-console-primary px-4 text-xs font-medium text-white disabled:opacity-50">Save default</button>
  </form>:null}
  {message?<p role="status" className="mt-2 text-xs text-console-muted">{message}</p>:null}
 </details>
}
