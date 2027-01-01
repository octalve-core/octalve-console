"use client";
import {CredentialInput,AuthenticatorInput} from "@/components/design-system/CredentialFields";
import {useEffect,useState,type FormEvent} from "react";
import {api} from "@/lib/api/client";
import type {DraftConnection} from "./connection-readback";
type ExceptionCase={id:number;gateway:string;event:string;state:string;case:{kind:string;case_id:string;state:string;amount_minor:number|null;currency:string|null}|null;created_at:string};
type RefundRequest={payment:string;reference:string;amount_minor:number;state:string};
function RefundRequestForm(){
 const [working,setWorking]=useState(false),[message,setMessage]=useState(""),[failed,setFailed]=useState(false);
 async function send(event:FormEvent<HTMLFormElement>){
  event.preventDefault();if(working)return;const form=event.currentTarget,fields=new FormData(form);
  const raw=String(fields.get("amount")||"");if(!/^\d{1,10}(?:\.\d{1,2})?$/.test(raw)){setFailed(true);setMessage("Enter a valid NGN amount.");return;}
  const [whole,fraction=""]=raw.split(".");const minor=Number(whole)*100+Number(fraction.padEnd(2,"0"));
  if(!Number.isSafeInteger(minor)||minor<=0){setFailed(true);setMessage("Enter a positive amount.");return;}
  const input={transaction_public_id:String(fields.get("payment")||"").trim(),amount_minor:minor,
    confirm_password:String(fields.get("password")||""),totp_code:String(fields.get("totp")||""),confirm_refund:fields.get("confirm")==="on"};
  form.reset();setWorking(true);setFailed(false);setMessage("");
  try{const result=await api.post<{reference:string;state:string}>("/payments/admin/refunds/request/",input);
    setMessage("Refund request "+result.reference+" · "+result.state+". Final movement requires provider confirmation. Do not submit again while unresolved.");
  }catch{setFailed(true);setMessage("Refund could not be qualified. Check the financial review before any further request.");}finally{setWorking(false)}
 }
 const field="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3 text-sm";
 return <form onSubmit={send} className="space-y-2 rounded-lg border border-console-line p-3">
 <h4 className="text-sm font-medium">Request live refund</h4>
 <p className="text-xs text-console-muted">This authorizes real money movement. Use the original verified payment's public UUID. An unresolved result is never automatically resubmitted.</p>
 <label className="block text-xs">Payment UUID<input name="payment" required maxLength={36} className={field}/></label>
 <label className="block text-xs">Refund amount (NGN)<input name="amount" inputMode="decimal" required className={field}/></label>
 <CredentialInput label="Current password" name="password" autoComplete="current-password" required className={field}/>
 <AuthenticatorInput name="totp" label="Authenticator code"/>
 <label className="flex gap-2 text-xs"><input name="confirm" type="checkbox" required/>I authorize the exact refund amount for this original payment.</label>
 <button type="submit" disabled={working} className="min-h-11 rounded-lg border border-console-line px-3 text-xs">{working?"Submitting…":"Authorize refund"}</button>
 {message?<p role={failed?"alert":"status"} className="break-words text-xs">{message}</p>:null}
 </form>
}
function DisputeResponseForm(){
 const [working,setWorking]=useState(false),[message,setMessage]=useState(""),[resolution,setResolution]=useState("merchant-accepted");
 async function send(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(working)return;const form=e.currentTarget,fields=new FormData(form);
  const raw=String(fields.get("amount")||"0");if(!/^\d{1,10}(?:\.\d{1,2})?$/.test(raw)){setMessage("Invalid NGN amount.");return;}
  const [whole,fraction=""]=raw.split(".");fields.set("amount_minor",String(Number(whole)*100+Number(fraction.padEnd(2,"0"))));
  fields.delete("amount");fields.set("confirm_resolution","true");if(resolution==="merchant-accepted")fields.delete("receipt");
  form.reset();setWorking(true);setMessage("");
  try{const result=await api.post<{case_id:string;state:string}>("/payments/admin/disputes/respond/",fields);
    setMessage("Dispute "+result.case_id+" · "+result.state+". Check supplier confirmation before another action.");
  }catch{setMessage("Response could not be qualified. Review the case before retrying.");}finally{setWorking(false)}
 }
 const field="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3 text-sm";
 return <form onSubmit={send} className="space-y-2 rounded-lg border border-console-line p-3">
 <h4 className="text-sm font-medium">Respond to verified dispute</h4>
 <p className="text-xs text-console-muted">Only factual evidence may be submitted. Accepting a dispute may refund real money.</p>
 <label className="block text-xs">Verified review event ID<input name="event_id" required inputMode="numeric" pattern="[0-9]+" className={field}/></label>
 <label className="block text-xs">Resolution<select name="resolution" value={resolution} onChange={e=>setResolution(e.target.value)} className={field}><option value="merchant-accepted">Accept dispute</option><option value="declined">Decline with evidence</option></select></label>
 {resolution==="merchant-accepted"?<label className="block text-xs">Refund amount NGN<input name="amount" required inputMode="decimal" className={field}/></label>:<><label className="block text-xs">Receipt (PDF or JPEG, max 3 MB)<input name="receipt" type="file" accept=".pdf,.jpg,.jpeg" required className={field}/></label><label className="block text-xs">Factual service details (required for fraud claims)<textarea name="service_details" maxLength={2000} className={field}/></label></>}
 <label className="block text-xs">Reason<textarea name="message" required maxLength={500} className={field}/></label>
 <CredentialInput label="Current password" name="confirm_password" autoComplete="current-password" required className={field}/>
 <AuthenticatorInput name="totp_code" label="Authenticator code"/>
 <label className="flex gap-2 text-xs"><input type="checkbox" required/>I authorize this exact dispute response.</label>
 <button disabled={working} className="min-h-11 rounded-lg border border-console-line px-3 text-xs">{working?"Submitting…":"Authorize dispute response"}</button>
 {message?<p role="status" className="break-words text-xs">{message}</p>:null}
 </form>
}
function CloseExceptionForm(){
 const [busy,setBusy]=useState(false),[message,setMessage]=useState("");
 async function close(e:FormEvent<HTMLFormElement>){e.preventDefault();if(busy)return;const form=e.currentTarget,f=new FormData(form);const body={transaction_public_id:String(f.get("payment")||""),confirm_password:String(f.get("password")||""),totp_code:String(f.get("totp")||""),confirm_close:f.get("confirm")==="on"};form.reset();setBusy(true);setMessage("");try{const r=await api.post<{state:string;fulfillment_hold_retained:boolean}>("/payments/admin/financial-exceptions/close/",body);setMessage(r.fulfillment_hold_retained?"Accounting review closed. Fulfillment hold retained because funds were returned.":"Case closed and review hold cleared.");}catch{setMessage("Case cannot be closed until independently verified evidence is complete.");}finally{setBusy(false)}}
 return <form onSubmit={close} className="space-y-2 rounded border p-3"><h4 className="text-sm font-medium">Close reconciled case</h4><label className="block text-xs">Payment UUID<input name="payment" required className="block w-full rounded border p-2"/></label><CredentialInput label="Password" name="password" autoComplete="current-password" required className="block w-full rounded border p-2"/><AuthenticatorInput name="totp" label="Authenticator code"/><label className="flex gap-2 text-xs"><input name="confirm" type="checkbox" required/>Close only after independent reconciliation.</label><button disabled={busy} className="rounded border p-2 text-xs">Verify and close</button>{message?<p role="status" className="text-xs">{message}</p>:null}</form>
}
type FinancialReview={gateway:string;observations?:NonNullable<ExceptionCase["case"]>[];payment:string;reference:string;closed:boolean;fulfillment_hold:boolean};
type Payout={reference:string;gateway:string;currency:string;amount:string;fee:string|null;net:string|null;batch:string|null;state:string};
export function FinancialExceptionReview({gateway="paystack"}:{gateway?:string}){
 const [payouts,setPayouts]=useState<Payout[]>([]);
 const [reviews,setReviews]=useState<FinancialReview[]>([]);
 const [rows,setRows]=useState<ExceptionCase[]|null>(null),[error,setError]=useState(false),[loading,setLoading]=useState(false),[requests,setRequests]=useState<RefundRequest[]>([]),[canRefund,setCanRefund]=useState(false),[canDispute,setCanDispute]=useState(false);
 async function refresh(){setLoading(true);setError(false);try{const r=await api.get<{payouts?:Payout[];cases:ExceptionCase[];requests:RefundRequest[];reviews:FinancialReview[];refund_execution_enabled:boolean;dispute_resolution_enabled:boolean}>("/payments/admin/financial-exceptions/");setRows(r.cases.filter(x=>x.gateway===gateway));setPayouts((r.payouts??[]).filter(x=>x.gateway===gateway));setRequests(gateway==="paystack"?r.requests:[]);setReviews(r.reviews.filter(x=>x.gateway===gateway));setCanRefund(gateway==="paystack"&&r.refund_execution_enabled);setCanDispute(gateway==="paystack"&&r.dispute_resolution_enabled)}catch{setError(true);setRows(null);setPayouts([]);setRequests([]);setReviews([]);setCanRefund(false);setCanDispute(false)}finally{setLoading(false)}}
 return <section className="space-y-2 rounded-lg border border-console-line p-3">
  <h4 className="text-sm font-medium">Financial exception review</h4>
  <p className="text-xs text-console-muted">Review payment evidence and settlement records.</p>
  <button type="button" disabled={loading} onClick={()=>void refresh()} className="min-h-10 rounded-lg border border-console-line px-3 text-xs">{loading?"Loading…":"Load financial cases"}</button>
  {error?<p role="alert" className="text-xs text-rose-700">Review unavailable.</p>:null}
  {payouts.length?<details className="rounded-lg border border-console-line p-3 text-xs">
   <summary className="cursor-pointer font-medium">Recent gateway payouts ({payouts.length})</summary>
   <p className="my-2 text-console-muted">Matched entries appear in the gateway’s payout records. Check bank credits separately.</p>
   {payouts.map(p=><div key={p.reference} className="space-y-1 break-words border-t border-console-line py-2">
    <p className="font-medium">{p.gateway} · {p.reference}</p>
    <span className={p.state==="provider_matched"?"text-emerald-700":"text-amber-800"}>{p.state.replaceAll("_"," ")} {p.batch??""}</span>
    <p className="tabular-nums">{p.currency} {p.amount} · Fee {p.fee??"pending"} · Net {p.net??"pending"}</p>
   </div>)}
  </details>:null}
  {canRefund?<RefundRequestForm/>:null}
  {reviews.some(x=>!x.closed)?<CloseExceptionForm/>:null}
  {canDispute?<DisputeResponseForm/>:null}
  {reviews.map(x=><div key={x.payment} className="break-words rounded border border-console-line p-2 text-xs"><p>{x.gateway} · {x.reference} · {x.closed?"Accounting review closed":"Review open"}</p><p className="font-mono select-all">{x.payment}</p>{x.observations?.map(o=><p key={o.kind+o.case_id}>{o.kind} {o.case_id} · {o.state} · {o.currency} {o.amount_minor===null?"—":(o.amount_minor/100).toFixed(2)}</p>)}<p>Fulfillment held</p></div>)}
  {requests.map(x=><p key={x.reference} className="break-words text-xs">Refund {x.reference} · {x.state} · NGN {(x.amount_minor/100).toFixed(2)}</p>)}
  {rows?.length===0&&reviews.length===0?<p className="text-xs text-console-muted">No recorded live cases.</p>:null}
  {rows?.map(row=><div key={row.id} className="break-words rounded-lg border border-console-line p-2 text-xs"><p className="font-medium">{row.gateway} · {row.event} · Event {row.id}</p><p>{row.state.replaceAll("_"," ")} · {new Date(row.created_at).toLocaleString("en-GB")}</p>{row.case?<p>Provider case {row.case.case_id} · {row.case.state}{row.case.amount_minor!==null&&row.case.currency?" · "+row.case.currency+" "+(row.case.amount_minor/100).toFixed(2):""}</p>:null}</div>)}
 </section>
}
type Status={binding_available:boolean;gateway_state:"live_bound"|"not_bound";connections:{id:string}[]};
export function PaystackLiveBinding({connection,onSaved}:{connection:DraftConnection;onSaved?:()=>void}){
 const [state,setState]=useState<Status|null>(null),[working,setWorking]=useState(false),[message,setMessage]=useState(""),[failed,setFailed]=useState(false);
 useEffect(()=>{let active=true;void api.get<Status>("/payments/admin/paystack-live-binding/").then(result=>{if(active)setState(result)}).catch(()=>{if(active)setState(null)});return()=>{active=false}},[connection.id,connection.credential_version]);
 async function bind(event:FormEvent<HTMLFormElement>){
  event.preventDefault();if(working||!state?.binding_available||!state.connections.some(c=>c.id===connection.id))return;
  const form=event.currentTarget,fields=new FormData(form);
  const input={connection_id:connection.id,confirm_password:String(fields.get("password")||""),totp_code:String(fields.get("totp")||""),accept_live:fields.get("accept")==="on"};
  form.reset();setWorking(true);setMessage("");setFailed(false);
  try{
   const result=await api.post<{gateway_state:string;binding_version:number}>("/payments/admin/paystack-live-binding/",input);
   if(result.gateway_state!=="live_bound"||result.binding_version!==connection.credential_version)throw Error("Invalid binding response");
   setMessage("Live credential bound. Collection and reconciliation require their separate release gates.");onSaved?.();
  }catch{setFailed(true);setMessage("Binding could not be approved. Verify the key, authenticator and resolve outstanding test/live transactions before changing gateway authority.");}
  finally{setWorking(false);}
 }
 const field="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3 text-sm";
 return <section className="mt-3 space-y-3 rounded-xl border border-console-line bg-white p-3">
  <h3 className="text-sm font-medium">Live Paystack gateway</h3>
  <p className="text-xs text-console-muted">Bind the saved live key. Unresolved transactions prevent gateway changes. No charge is made.</p>
  <p className="text-xs text-console-muted">Binding: {state?.gateway_state==="live_bound"?"Live authority configured":state?"Not bound":"Status unavailable"}</p>
  {state?.binding_available?<form onSubmit={bind} className="space-y-3">
   <CredentialInput label="Current account password" name="password"  autoComplete="current-password" required className={field}/>
   <AuthenticatorInput name="totp" label="Fresh authenticator code"/>
   <label className="flex items-start gap-2 text-xs"><input type="checkbox" name="accept" required/>Approve live gateway binding for this exact saved connection.</label>
   <button disabled={working} className="min-h-11 rounded-lg bg-console-primary px-3 text-sm font-medium text-white disabled:opacity-50">{working?"Verifying…":"Bind live key"}</button>
  </form>:<p className="text-xs text-console-muted">Live binding is not currently available.</p>}
  <details className="rounded-lg border border-console-line p-3"><summary className="cursor-pointer text-sm font-medium">Financial exception review</summary><div className="mt-3"><FinancialExceptionReview/></div></details>
  {message&&<p role={failed?"alert":"status"} className={"text-xs "+(failed?"text-rose-700":"text-emerald-700")}>{message}</p>}
 </section>
}
