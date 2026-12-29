"use client";
import {useEffect,useRef,useState,type FormEvent} from "react";
import {Panel} from "@/components/design-system/Panel";
import {api} from "@/lib/api/client";

type Website={available:boolean;mode:"off"|"parking"|"forwarding";destination:string;active:boolean;txt_name:string;txt_value:string;ipv4:string|null;ipv6:string|null;checked_at:string|null};
type WebsiteAction="configure"|"verify"|"disable";
const input="min-h-11 w-full rounded-lg border border-console-line bg-white px-3 text-sm";

export function DomainWebsiteControls({domainId}:{domainId:string}){
 const path="/domains/domains/"+encodeURIComponent(domainId)+"/website/";
 const [data,setData]=useState<Website|null>(null),[mode,setMode]=useState<"parking"|"forwarding">("parking"),[target,setTarget]=useState("");
 const [action,setAction]=useState<WebsiteAction|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const dialog=useRef<HTMLDialogElement>(null),password=useRef<HTMLInputElement>(null);
 useEffect(()=>{let current=true;void api.get<Website>(path).then(value=>{if(current){setData(value);setMode(value.mode==="forwarding"?"forwarding":"parking");setTarget(value.destination);}}).catch(()=>{if(current)setError("Website settings could not be loaded.");});return()=>{current=false;};},[path]);
 useEffect(()=>{if(action&&!dialog.current?.open)dialog.current?.showModal();if(!action&&dialog.current?.open)dialog.current.close();},[action]);
 function request(next:WebsiteAction){setError("");setAction(next);}
 function close(){if(!busy){if(password.current)password.current.value="";setAction(null);}}
 async function confirm(event:FormEvent<HTMLFormElement>){
  event.preventDefault();if(!action||busy||!password.current)return;
  const value=password.current.value;password.current.value="";setBusy(true);setError("");
  try{
   const payload=action==="configure"?{action,password:value,mode,destination:mode==="forwarding"?target:""}:{action,password:value};
   const result=await api.post<Website>(path,payload);
   setData(result);setAction(null);
   if(action==="verify"&&!result.active)setError("The required TXT and address records could not be confirmed. Check DNS and try again.");
  }catch{setError("Could not update the website. Check your settings and account password.");}
  finally{setBusy(false);}
 }
 if(data&&!data.available&&data.mode==="off")return null;
 if(!data)return error?<Panel><p role="alert" className="text-sm text-console-muted">{error}</p></Panel>:null;
 return <Panel>
  <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-base font-medium">Domain website</h3>
   <span className="rounded-full bg-slate-100 px-3 py-1 text-xs text-console-muted">{data.active?"DNS verified":data.mode==="off"?"Not configured":"DNS verification required"}</span></div>
  {data.available?<form onSubmit={event=>{event.preventDefault();request("configure");}} className="mt-4 space-y-3">
   <label className="block text-xs">Website mode<select className={input} value={mode} onChange={event=>setMode(event.target.value==="forwarding"?"forwarding":"parking")}><option value="parking">Park domain</option><option value="forwarding">Forward to a website</option></select></label>
   {mode==="forwarding"?<label className="block text-xs">HTTPS destination<input className={input} type="url" value={target} onChange={event=>setTarget(event.target.value)} placeholder="https://your-website.com" required maxLength={2048}/></label>:null}
   <button className="min-h-11 rounded-lg bg-console-primary px-4 text-sm font-medium text-white" type="submit">Save website settings</button>
  </form>:null}
  {data.mode!=="off"?<div className="mt-4 space-y-3 border-t border-console-line pt-4">
   {data.available?<><p className="text-sm text-console-muted">Add these records at your authoritative DNS provider. Keep existing mail records unchanged.</p>
    <div className="space-y-2 rounded-lg bg-slate-50 p-3 text-xs">
      <p className="break-all"><strong>TXT</strong> {data.txt_name}: {data.txt_value}</p>
      <p className="break-all"><strong>A</strong> @: {data.ipv4}</p>
      {data.ipv6?<p className="break-all"><strong>AAAA</strong> @: {data.ipv6}</p>:<p>Remove conflicting AAAA records for this website.</p>}
    </div>
    <p className="text-xs text-console-muted">HTTPS certificates are requested by the domain edge after DNS verification. DNS verification is not a certificate issuance receipt.</p>
    <button onClick={()=>request("verify")} type="button" className="min-h-11 rounded-lg border border-console-line px-4 text-sm font-medium">Verify DNS</button></>:<p className="text-sm text-console-muted">Domain website service is currently unavailable.</p>}
   <button type="button" onClick={()=>request("disable")} className="min-h-11 rounded-lg px-3 text-sm text-rose-700">Disable website</button>
  </div>:null}
  {error&&!action?<p role="alert" className="mt-3 text-sm text-rose-700">{error}</p>:null}
  <dialog ref={dialog} aria-labelledby="website-confirm-title" onCancel={event=>{event.preventDefault();close();}} className="m-auto w-[calc(100%-2rem)] max-w-sm rounded-xl border border-console-line bg-white p-5 text-console-ink backdrop:bg-black/45">
   <form onSubmit={confirm} className="space-y-4">
    <h2 id="website-confirm-title" className="text-base font-medium">Confirm website settings</h2>
    <label className="block text-sm">Account password<input ref={password} className={input} type="password" autoComplete="current-password" required maxLength={512}/></label>
    {error?<p role="alert" className="text-xs text-rose-700">{error}</p>:null}
    <div className="flex justify-end gap-2"><button type="button" disabled={busy} onClick={close} className="min-h-11 rounded-lg border border-console-line px-4 text-sm">Cancel</button><button disabled={busy} type="submit" className="min-h-11 rounded-lg bg-console-primary px-4 text-sm font-medium text-white">{busy?"Confirming…":"Confirm"}</button></div>
   </form>
  </dialog>
 </Panel>;
}
