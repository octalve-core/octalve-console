"use client";
import {useEffect,useState,type FormEvent} from "react";
import {CredentialInput,AuthenticatorInput} from "@/components/design-system/CredentialFields";
import {api} from "@/lib/api/client";
import {FinancialExceptionReview} from "./PaystackLiveBinding";
import type {DraftConnection} from "./connection-readback";
type Status={binding_available:boolean;gateway_state:string;connections:{id:string}[]};
export function AlternativeGatewayBinding({connection}:{connection:DraftConnection}){
 const [status,setStatus]=useState<Status|null>(null),[busy,setBusy]=useState(false),[message,setMessage]=useState("");
 const route="/payments/admin/live-binding/"+encodeURIComponent(connection.adapter_key)+"/";
 const name=connection.adapter_key==="monnify"?"Monnify":"Flutterwave";
 useEffect(()=>{let active=true;void api.get<Status>(route).then(r=>{if(active)setStatus(r)}).catch(()=>{if(active)setStatus(null)});return()=>{active=false}},[route,connection.credential_version]);
 async function bind(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(busy||!status?.binding_available||!status.connections.some(c=>c.id===connection.id))return;
  const form=e.currentTarget,f=new FormData(form);
  const input={connection_id:connection.id,confirm_password:String(f.get("password")||""),totp_code:String(f.get("totp")||""),accept_live:f.get("accept")==="on"};
  form.reset();setBusy(true);setMessage("");
  try{const r=await api.post<{gateway_state:string;binding_version:number}>(route,input);if(r.gateway_state!=="live_bound"||r.binding_version!==connection.credential_version)throw Error();setStatus(await api.get<Status>(route));setMessage("Live binding saved. Configure the provider webhook and verify delivery before accepting customer payments.");}
  catch{setMessage("Binding could not be confirmed. Check credentials and unresolved payment attempts.");}
  finally{setBusy(false)}
 }
 const webhook="https://api.cloud.octalve.com/api/payments/webhook/"+connection.adapter_key+"/";
 return <section className="space-y-3 rounded-lg border border-console-line p-3">
 <h3 className="text-sm font-medium">Live {name} collection</h3>
 <p className="text-xs text-console-muted">{status?.gateway_state==="live_bound"?"Live authority configured":status?"Not bound":"Status unavailable"}</p>
 <p className="text-xs">Provider webhook URL <code className="block select-all break-all text-console-muted">{webhook}</code></p>
 <p className="text-xs text-console-muted">{connection.adapter_key==="flutterwave"?"Use the same webhook secret hash in Flutterwave v3 and the encrypted connection.":"Use the live contract code from your Monnify dashboard."} Refunds and disputes are managed in the provider dashboard.</p>
 {status?.binding_available&&status.gateway_state!=="live_bound"?<form onSubmit={bind} className="space-y-3">
 <CredentialInput label="Current password" name="password" autoComplete="current-password" required className="min-h-11 w-full rounded border border-console-line px-3"/>
 <AuthenticatorInput name="totp" label="Authenticator code"/>
 <label className="flex gap-2 text-xs"><input type="checkbox" name="accept" required/>Authorize live collection on this connection. I have configured the provider webhook.</label>
 <button disabled={busy} className="min-h-11 rounded-lg bg-console-primary px-3 text-sm text-white disabled:opacity-50">{busy?"Verifying…":"Bind live gateway"}</button>
 </form>:null}
 {status?.gateway_state==="live_bound"?<FinancialExceptionReview key={connection.adapter_key} gateway={connection.adapter_key}/>:null}
 {message?<p role="status" className="text-xs">{message}</p>:null}
 </section>;
}
