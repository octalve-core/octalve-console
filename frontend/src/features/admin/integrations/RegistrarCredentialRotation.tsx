"use client";
import {useRef,useState,type FormEvent} from "react";
import {SensitiveActionDialog,type StepUpCredentials} from "@/components/design-system/SensitiveActionDialog";
import {CredentialInput} from "@/components/design-system/CredentialFields";
import {api, ApiError} from "@/lib/api/client";
import type {DraftConnection} from "./connection-readback";

export function RegistrarCredentialRotation({connection,onSaved}:{connection:DraftConnection;onSaved:()=>void}){
 const form=useRef<HTMLFormElement>(null);
 const [open,setOpen]=useState(false),[confirm,setConfirm]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const fields=connection.adapter_key==="spaceship"?["api_key","api_secret"]:connection.adapter_key==="nira"?["registry_password"]:["hetzner","digitalocean"].includes(connection.adapter_key)?["api_token"]:["api_key"];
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
  }catch(error){
   setConfirm(false);
   setError(error instanceof ApiError&&error.status===409
    ?"Review pending orders and supplier actions before rotating this connection."
    :"Credentials could not be replaced. Enter the new credentials and try again.");
  }
  finally{setBusy(false);}
 }
 if(connection.state!=="draft"||!["resellerclub","namecheap","opensrs","spaceship","dynadot","nira","digitalocean","hetzner","vultr"].includes(connection.adapter_key))return null;
 return <div className="mt-3 space-y-2">
  {!open?<button type="button" className="min-h-11 rounded-lg border border-console-line bg-white px-3 text-xs font-medium" onClick={()=>{setOpen(true);setNotice("");}}>Replace API credentials</button>:<form ref={form} onSubmit={prepare} autoComplete="off" className="space-y-3 rounded-lg border border-console-line bg-white p-3">
   <p className="text-xs text-console-muted">After rotation, verify the connection, refresh inventory and reauthorize existing resources.</p>
   {fields.map(key=><CredentialInput key={key} label={key==="api_token"?"New API token":key==="api_key"?"New API key":key==="registry_password"?"New registry password":"New API secret"} name={key} autoComplete="new-password" required minLength={key==="registry_password"?6:12} maxLength={4096}/>)}
   <div className="flex gap-2"><button type="button" onClick={close} disabled={busy} className="min-h-11 rounded-lg border border-console-line px-3 text-xs">Cancel</button><button type="submit" disabled={busy} className="min-h-11 rounded-lg bg-console-primary px-3 text-xs font-medium text-white">Replace credentials</button></div>
   {error?<p role="alert" className="text-xs text-rose-700">{error}</p>:null}
  </form>}
  {notice?<p role="status" className="text-xs text-emerald-700">{notice}</p>:null}
  <SensitiveActionDialog open={confirm} title="Replace supplier credentials" busy={busy} error={error} onClose={()=>{setConfirm(false);form.current?.reset();}} onConfirm={auth=>void rotate(auth)}/>
 </div>;
}
