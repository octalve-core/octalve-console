"use client";
import {useRef,useState,type FormEvent} from "react";
import {SensitiveActionDialog,type StepUpCredentials} from "@/components/design-system/SensitiveActionDialog";
import {api} from "@/lib/api/client";
import type {DraftConnection} from "./connection-readback";

export function RegistrarCredentialRotation({connection,onSaved}:{connection:DraftConnection;onSaved:()=>void}){
 const form=useRef<HTMLFormElement>(null);
 const [open,setOpen]=useState(false),[confirm,setConfirm]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const fields=connection.adapter_key==="spaceship"?["api_key","api_secret"]:connection.adapter_key==="nira"?["registry_password"]:["api_key"];
 function close(){if(busy)return;setOpen(false);setConfirm(false);form.current?.reset();setError("");}
 function prepare(e:FormEvent<HTMLFormElement>){e.preventDefault();setError("");setConfirm(true);}
 async function rotate(auth:StepUpCredentials){
  if(!form.current||busy)return;
  const data=new FormData(form.current),secrets=Object.fromEntries(fields.map(key=>[key,String(data.get(key)||"")]));
  form.current.reset();setBusy(true);setError("");
  try{
   const result=await api.post<DraftConnection>("/providers/connections/"+encodeURIComponent(connection.id)+"/rotate/",{secrets,...auth});
   if(result.id!==connection.id||result.credential_version!==connection.credential_version+1)throw Error();
   setConfirm(false);setOpen(false);setNotice("Credentials replaced. Verify the new credentials before use.");onSaved();
  }catch{setConfirm(false);setError("Credentials could not be replaced. Enter the new credentials and try again.");}
  finally{setBusy(false);}
 }
 if(connection.state!=="draft"||!["spaceship","dynadot","nira"].includes(connection.adapter_key))return null;
 return <div className="mt-3 space-y-2">
  {!open?<button type="button" className="min-h-11 rounded-lg border border-console-line bg-white px-3 text-xs font-medium" onClick={()=>{setOpen(true);setNotice("");}}>Replace API credentials</button>:<form ref={form} onSubmit={prepare} autoComplete="off" className="space-y-3 rounded-lg border border-console-line bg-white p-3">
   <p className="text-xs text-console-muted">Replace the saved key. Previous credentials will no longer be used.</p>
   {fields.map(key=><label key={key} className="block text-xs">{key==="api_key"?"New API key":key==="registry_password"?"New registry password":"New API secret"}<input name={key} type="password" autoComplete="new-password" required minLength={key==="registry_password"?6:12} maxLength={4096} className="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3"/></label>)}
   <div className="flex gap-2"><button type="button" onClick={close} disabled={busy} className="min-h-11 rounded-lg border border-console-line px-3 text-xs">Cancel</button><button type="submit" disabled={busy} className="min-h-11 rounded-lg bg-console-primary px-3 text-xs font-medium text-white">Replace credentials</button></div>
   {error?<p role="alert" className="text-xs text-rose-700">{error}</p>:null}
  </form>}
  {notice?<p role="status" className="text-xs text-emerald-700">{notice}</p>:null}
  <SensitiveActionDialog open={confirm} title="Replace registrar credentials" busy={busy} error={error} onClose={()=>{setConfirm(false);form.current?.reset();}} onConfirm={auth=>void rotate(auth)}/>
 </div>;
}
