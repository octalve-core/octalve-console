"use client";
import {CredentialInput,AuthenticatorInput} from "@/components/design-system/CredentialFields";
import {useEffect,useState,type FormEvent} from "react";
import {api} from "@/lib/api/client";
import type {DraftConnection} from "./connection-readback";
export function MailSenderPolicy({connection,onSaved}:{connection:DraftConnection;onSaved?:()=>void}){
 const [working,setWorking]=useState(false),[message,setMessage]=useState(""),[failed,setFailed]=useState(false);
 const [authorized,setAuthorized]=useState(false),[editing,setEditing]=useState(false);
 useEffect(()=>{let alive=true;void api.get<{senders:{key:string;draft_connections:number;live_verified:boolean;sending_enabled:boolean}[]}>("/settings/console-mail/senders/").then(r=>{if(alive)setAuthorized(r.senders.some(s=>s.key===connection.adapter_key&&s.draft_connections===1&&s.live_verified===true));}).catch(()=>{if(alive)setAuthorized(false)});return()=>{alive=false;};},[connection.id,connection.credential_version,connection.adapter_key]);
 async function approve(event:FormEvent<HTMLFormElement>){
  event.preventDefault();if(working||connection.state!=="draft"||connection.environment!=="live"||!["brevo","resend"].includes(connection.adapter_key))return;
  const form=event.currentTarget,fields=new FormData(form);
  const input={sender_email:String(fields.get("sender")||""),confirm_password:String(fields.get("password")||""),totp_code:String(fields.get("totp")||""),accept:fields.get("accept")==="on"};
  form.reset();setWorking(true);setMessage("");setFailed(false);
  try{
   const result=await api.post<{configured:boolean;delivery_enabled:boolean}>("/providers/connections/"+encodeURIComponent(connection.id)+"/mail-policy/",input);
   if(result.configured!==true||typeof result.delivery_enabled!=="boolean")throw Error("Unexpected sender approval");
   setAuthorized(true);setEditing(false);setMessage(result.delivery_enabled?"Sender approved. Check sender settings and test delivery.":"Sender approved. Transactional delivery is disabled.");
   onSaved?.();
  }catch{setFailed(true);setMessage("Sender approval failed. Verify the provider domain, sender address and current authenticator.");}
  finally{setWorking(false);}
 }
 const field="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3 text-sm";
 if(authorized&&!editing)return <section className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 space-y-2"><h3 className="text-sm font-medium text-emerald-800">Sender authorized</h3>{message?<p role="status" className="text-xs text-emerald-800">{message}</p>:null}<div className="flex flex-wrap gap-3"><a className="text-sm font-medium text-console-primary" href="/admin/settings/notifications">Open Communications Studio</a><button type="button" className="text-sm text-console-muted" onClick={()=>setEditing(true)}>Change sender</button></div></section>;
 return <form onSubmit={approve} className="mt-3 space-y-3 rounded-xl border border-console-line bg-white p-3">
  <h3 className="text-sm font-medium">Authorize transactional sender</h3>
  <p className="text-xs leading-5 text-console-muted">Use an address on the verified sending domain.</p>
  <label className="block text-xs">Verified sender email<input name="sender" type="email" required maxLength={254} className={field}/></label>
  <CredentialInput label="Current account password" name="password"  autoComplete="current-password" required className={field}/>
  <AuthenticatorInput name="totp" label="Fresh authenticator code"/>
  <label className="flex items-start gap-2 text-xs"><input name="accept" type="checkbox" required/>Authorize transactional email delivery.</label>
  <button disabled={working} className="min-h-11 rounded-lg bg-console-primary px-3 text-sm font-medium text-white disabled:opacity-50">{working?"Verifying sender…":"Approve sender"}</button>
  {message&&<p role={failed?"alert":"status"} className={"text-xs "+(failed?"text-rose-700":"text-emerald-700")}>{message}</p>}
 </form>
}
