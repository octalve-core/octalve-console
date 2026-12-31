"use client";
import {CredentialInput,AuthenticatorInput} from "@/components/design-system/CredentialFields";
import {useState,type FormEvent,type ReactNode} from "react";
import {api} from "@/lib/api/client";
import {ComputeInventory} from "./ComputeInventory";
import {HostingSupplierPolicy} from "./HostingSupplierPolicy";
import {MailSenderPolicy} from "./MailSenderPolicy";
import {AlternativeGatewayBinding} from "./AlternativeGatewayBinding";
import {PaystackLiveBinding} from "./PaystackLiveBinding";
import {ShieldCheck,AlertTriangle} from "lucide-react";
import type {DraftConnection} from "./connection-readback";

type Receipt={verified:boolean;adapter_key:string;credential_version:number;
 execution_enabled:false;checked_at:string;evidence:Record<string,unknown>};
function OptionalAction({title,children}:{title:string;children:ReactNode}){
 const [open,setOpen]=useState(false);
 return <div className="rounded-lg border border-console-line"><button type="button" aria-expanded={open} onClick={()=>setOpen(v=>!v)} className="flex min-h-11 w-full items-center justify-between gap-2 px-3 text-sm font-medium">{title}<span aria-hidden="true">{open?"−":"+"}</span></button>{open?<div className="px-3 pb-3">{children}</div>:null}</div>;
}
export function SavedConnectionActions({connection,onVerified}:{
 connection:DraftConnection;onVerified?:()=>void;
}){
 const [working,setWorking]=useState(false),[message,setMessage]=useState(""),[failed,setFailed]=useState(false);
 const hosting=["directadmin","cpanel-whm"].includes(connection.adapter_key);
 const supported=connection.supports_verification??["cloudflare-dns","cloudflare-registrar","cloudflare-registrar-live","brevo","paystack"].includes(connection.adapter_key);
 async function check(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(working||!supported||connection.state!=="draft")return;
  const form=e.currentTarget,fields=new FormData(form);
  const payload={confirm_password:String(fields.get("password")||""),
                 totp_code:String(fields.get("totp")||"")};
  form.reset();setWorking(true);setMessage("");setFailed(false);
  try{
   const result=await api.post<Receipt>(
    "/providers/connections/"+encodeURIComponent(connection.id)+"/verify/",payload);
   if(result.verified!==true||result.execution_enabled!==false||
      result.adapter_key!==connection.adapter_key)throw Error("Invalid provider evidence");
   if(hosting){
    if(typeof result.evidence.package_count!=="number"||typeof result.evidence.supplier_active!=="boolean"||result.evidence.provisioning_enabled!==false)throw Error("Invalid hosting inventory evidence");
    setMessage(result.evidence.package_count+" hosting packages imported into Catalogue → Suppliers & Inventory. Review pricing and capabilities there. No hosting accounts were created.");
   }else setMessage("Provider access verified on "+new Date(result.checked_at).toLocaleString("en-GB")+
    ". No changes were made to the provider account.");
   onVerified?.();
  }catch{
   setFailed(true);setMessage("We couldn't verify access. Check your provider permissions and account security, then try again.");
  }finally{setWorking(false);}
 }
 if(!supported||connection.state==="revoked")return null;
 const verification=<form autoComplete="off" onSubmit={check} className="mt-3 space-y-2 rounded-lg border border-console-line bg-white p-3">
  <p className="flex items-center gap-2 text-xs font-medium text-console-ink"><ShieldCheck className="h-4 w-4 text-console-primary" aria-hidden="true"/>Verify provider access</p>
  <p className="text-xs leading-5 text-console-muted">{hosting?"Verify access and import packages. No accounts are created.":"Read-only access check. No purchases or provider changes."}</p>
  <CredentialInput label="Current account password" name="password" autoComplete="off" required
    className="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3"/>
  <AuthenticatorInput name="totp" label="Fresh authenticator code"/>
  <button type="submit" disabled={working} className="min-h-11 w-full rounded-lg bg-console-primary px-3 text-sm font-medium text-white disabled:opacity-50">
   {working?"Verifying…":hosting?"Verify and import packages":"Verify access"}</button>
  {message?<p role={failed?"alert":"status"} className={"text-xs leading-5 "+(failed?"text-rose-700":"text-emerald-700")}>
   {failed?<AlertTriangle aria-hidden="true" className="mr-1 inline h-4 w-4"/>:null}{message}</p>:null}
 </form>;
 if(connection.verification_status!=="verified")return verification;
 return <>{connection.adapter_key==="nira"?<RegistryCheck connection={connection}/>:null}{connection.environment==="live"&&["digitalocean","hetzner","vultr"].includes(connection.adapter_key)?<ComputeInventory connection={connection}/>:null}{["cloudflare-registrar-live","resellerclub","namecheap","opensrs","spaceship","dynadot"].includes(connection.adapter_key)&&connection.environment==="live"&&connection.verification_status==="verified"?<><RegistrarExecutionPolicy connection={connection}/><OptionalAction title="Reauthorize existing domain"><RegistrarReauthorization connection={connection}/></OptionalAction></>:null}{connection.adapter_key==="cloudflare-registrar-live"&&connection.environment==="live"&&connection.verification_status==="verified"?<OptionalAction title="Registration status"><RegistrarRegistrationReview connection={connection}/></OptionalAction>:null}{connection.adapter_key==="resellerclub"&&connection.environment==="live"&&connection.verification_status==="verified"?<OptionalAction title="Supplier pricing and publication"><RegistrarRatePublication connection={connection}/></OptionalAction>:null}{["flutterwave","monnify"].includes(connection.adapter_key)&&connection.environment==="live"&&connection.verification_status==="verified"?<AlternativeGatewayBinding connection={connection}/>:null}{connection.adapter_key==="paystack"&&connection.environment==="live"&&connection.verification_status==="verified"?<PaystackLiveBinding connection={connection} onSaved={onVerified}/>:null}{["brevo","resend"].includes(connection.adapter_key)&&connection.environment==="live"&&connection.verification_status==="verified"?<MailSenderPolicy connection={connection} onSaved={onVerified}/>:null}{hosting&&connection.hosting_policy_available===true&&connection.environment==="live"&&connection.verification_status==="verified"?<HostingSupplierPolicy connection={connection} onSaved={onVerified}/>:null}<OptionalAction title="Recheck provider access">{verification}</OptionalAction></>;
}

function RegistryCheck({connection}:{connection:DraftConnection}){
 const [busy,setBusy]=useState(false),[result,setResult]=useState(""),[error,setError]=useState(false);
 async function check(event:FormEvent<HTMLFormElement>){
  event.preventDefault();
  if(busy)return;
  const form=event.currentTarget,fields=new FormData(form),domain=String(fields.get("domain")??"").toLowerCase().trim();
  const body={registry_domain:domain,confirm_password:String(fields.get("password")??""),totp_code:String(fields.get("totp")??"")};
  form.reset();setBusy(true);setResult("");setError(false);
  try{
   const r=await api.post<Receipt>("/providers/connections/"+encodeURIComponent(connection.id)+"/verify/",body);
   if(r.verified!==true||r.adapter_key!=="nira"||r.credential_version!==connection.credential_version||
      r.evidence.domain!==domain||typeof r.evidence.available!=="boolean"||r.execution_enabled!==false)throw Error();
   setResult(domain+(r.evidence.available?" is available":" is unavailable")+". Registry check only. No reservation was made.");
  }catch{setError(true);setResult("Check the domain, registry access and authenticator code.");}
  finally{setBusy(false);}
 }
 const field="mt-1 min-h-11 w-full rounded-lg border border-console-line bg-white px-3 text-sm";
 return <form onSubmit={check} className="space-y-3 rounded-lg border border-console-line p-3">
  <h4 className="text-sm font-medium">Check a Nigerian domain</h4>
  <label className="block text-xs">Domain<input name="domain" required autoComplete="off" maxLength={70} placeholder="example.com.ng" className={field}/></label>
  <CredentialInput label="Current password" name="password" required autoComplete="current-password" className={field}/>
  <AuthenticatorInput name="totp" label="Authenticator code"/>
  <button type="submit" disabled={busy} className="min-h-11 rounded-lg border border-console-line px-3 text-xs">{busy?"Checking…":"Check availability"}</button>
  {result?<p role={error?"alert":"status"} className={error?"text-xs text-rose-700":"text-xs text-console-ink"}>{result}</p>:null}
 </form>;
}

function RegistrarRegistrationReview({connection}:{connection:DraftConnection}){
 const [result,setResult]=useState<{domain_name:string;status:string;registered_at?:string;expires_at?:string}|null>(null),[working,setWorking]=useState(false),[error,setError]=useState(false);
 async function read(event:FormEvent<HTMLFormElement>){
  event.preventDefault();if(working)return;const form=event.currentTarget,fields=new FormData(form);
  const input={domain:String(fields.get("domain")||"").toLowerCase().trim(),confirm_password:String(fields.get("password")||""),totp_code:String(fields.get("totp")||"")};
  form.reset();setWorking(true);setError(false);setResult(null);
  try{const response=await api.post<{verified:boolean;registration:{domain_name:string;status:string;registered_at?:string;expires_at?:string};execution_enabled:boolean}>("/providers/connections/"+encodeURIComponent(connection.id)+"/registrar-registration-status/",input);
    if(!response.verified||response.execution_enabled||response.registration.domain_name!==input.domain)throw Error("Unverified response");setResult(response.registration);
  }catch{setError(true)}finally{setWorking(false)}
 }
 const field="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3 text-sm";
 return <form onSubmit={read} className="mt-3 space-y-2 rounded-lg border border-console-line bg-white p-3">
  <h4 className="text-sm font-medium">Registrar registration review</h4>
  <p className="text-xs text-console-muted">Read-only .com or .net registration status; not proof of customer ownership.</p>
  <label className="block text-xs">Domain name<input name="domain" required maxLength={253} placeholder="example.com" className={field}/></label>
  <CredentialInput label="Current password" name="password"  required autoComplete="current-password" className={field}/>
  <AuthenticatorInput name="totp" label="Fresh authenticator code"/>
  <button type="submit" disabled={working} className="min-h-11 rounded-lg border border-console-line px-3 text-xs">{working?"Checking…":"Read registration status"}</button>
  {error?<p role="alert" className="text-xs text-rose-700">Registration could not be verified.</p>:null}
  {result?<div role="status" className="break-words text-xs"><p>{result.domain_name} · {result.status.replaceAll("_"," ")}</p>{result.expires_at?<p>Registrar expiry: {new Date(result.expires_at).toLocaleDateString("en-GB")}</p>:null}</div>:null}
 </form>
}

function RegistrarExecutionPolicy({connection}:{connection:DraftConnection}){
 const [working,setWorking]=useState(false),[message,setMessage]=useState(""),[failed,setFailed]=useState(false);
 async function save(event:FormEvent<HTMLFormElement>){
  event.preventDefault();if(working)return;const form=event.currentTarget,fields=new FormData(form);
  const data={registration:fields.get("operation")==="enable",dedicated_account:fields.get("dedicated")==="on",
    ...(["resellerclub","namecheap","opensrs","spaceship","dynadot"].includes(connection.adapter_key)?{nameservers:String(fields.get("nameservers")||"").split(/[,\s]+/).filter(Boolean).map(s=>s.toLowerCase())}:{}),
    confirm_password:String(fields.get("password")||""),totp_code:String(fields.get("totp")||"")};
  form.reset();setWorking(true);setFailed(false);setMessage("");
  try{const result=await api.post<{registration_enabled:boolean}>("/providers/connections/"+encodeURIComponent(connection.id)+"/registrar-policy/",data);
   setMessage(result.registration_enabled?"Live registration authority saved for this credential version. Publish current TLD rates before accepting orders.":"Live registration authority revoked.");
  }catch{setFailed(true);setMessage("Registrar policy could not be approved. Check security prerequisites.");}finally{setWorking(false)}
 }
 const field="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3 text-sm";
 return <form onSubmit={save} className="mt-3 space-y-2 rounded-lg border border-console-line bg-white p-3">
 <h4 className="text-sm font-medium">Live registration authority</h4>
 <p className="text-xs text-console-muted">Allows real purchases for supported standard domains after verified payment.</p>
 <label className="block text-xs">Registration policy<select name="operation" required className={field}><option value="disable">Disabled</option><option value="enable">Enable paid registration</option></select></label>
 {["resellerclub","namecheap","opensrs","spaceship","dynadot"].includes(connection.adapter_key)?<label className="block text-xs">Initial nameservers (comma-separated, at least two)<input name="nameservers" required placeholder="ns1.example.com, ns2.example.com" className={field}/></label>:null}
 <label className="flex gap-2 text-xs"><input name="dedicated" type="checkbox" required/>I confirm Octalve controls this dedicated account and orders run only through this console.{connection.adapter_key==="spaceship"?" I checked the available balance. Spaceship does not report it here.":["namecheap","dynadot"].includes(connection.adapter_key)?" Supplier automatic renewal is disabled.":""}</label>
 <CredentialInput label="Current password" name="password" required autoComplete="current-password" className={field}/>
 <AuthenticatorInput name="totp" label="Authenticator code"/>
 <button type="submit" disabled={working} className="min-h-11 rounded-lg border border-console-line px-3 text-xs">{working?"Saving…":"Save registrar authority"}</button>
 {message?<p role={failed?"alert":"status"} className="text-xs">{message}</p>:null}
 </form>
}

function RegistrarRatePublication({connection}:{connection:DraftConnection}){
 const [working,setWorking]=useState(false),[message,setMessage]=useState(""),[failed,setFailed]=useState(false);
 const [quote,setQuote]=useState<{supplier_quote:string;availability:{currency:string;registration_cost:string;renewal_cost:string;transfer_cost?:string};expires_at:string;tld:string;revision:number}|null>(null);
 const field="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3 text-sm";
 async function read(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(working)return;const form=e.currentTarget,fields=new FormData(form);const domain=String(fields.get("domain")||"").trim().toLowerCase();
  const body={domain,confirm_password:String(fields.get("password")||""),totp_code:String(fields.get("totp")||"")};
  form.reset();setWorking(true);setFailed(false);setQuote(null);setMessage("");
  try{
   const r=await api.post<{verified:boolean;supplier_quote:string|null;availability:{currency:string;registration_cost:string;renewal_cost:string;transfer_cost?:string};expires_at:string}>("/providers/connections/"+encodeURIComponent(connection.id)+"/registrar-quote/",body);
   if(!r.verified||!r.supplier_quote)throw Error();
   const tld="."+domain.split(".").pop();
   const cards=await api.get<{results:{tld:string;revision:number}[]}>("/domains/admin/tld-price-cards/");
   const card=cards.results.find(c=>c.tld===tld);
   if(!card)throw Error("draft");
   setQuote({supplier_quote:r.supplier_quote,availability:r.availability,expires_at:r.expires_at,tld,revision:card.revision});
  }catch{setFailed(true);setMessage("Supplier quote unavailable. Save the TLD price draft in Catalogue first, then retry with an available standard name.");}finally{setWorking(false)}
 }
 async function publish(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(working||!quote)return;const form=e.currentTarget,fields=new FormData(form);
  const body={tld:quote.tld,expected_revision:quote.revision,action:"publish",supplier_quote:quote.supplier_quote,pricing_mode:"fixed",
    ngn_per_supplier_unit:String(fields.get("fx")||"1"),registration:String(fields.get("registration")||""),renewal:String(fields.get("renewal")||""),
    confirm_password:String(fields.get("password")||""),totp_code:String(fields.get("totp")||"")};
  form.reset();setWorking(true);setFailed(false);setMessage("");
  try{await api.post("/domains/admin/tld-price-cards/publication/",body);setQuote(null);setMessage("Supplier-bound rates published. Transfer price uses the reviewed draft.");}
  catch{setFailed(true);setMessage("Publication refused. Recheck the current quote, transfer draft, rates and authenticator.");}finally{setWorking(false)}
 }
 return <div className="mt-3 space-y-3 rounded-lg border border-console-line bg-white p-3">
  <h4 className="text-sm font-medium">ResellerClub pricing and publication</h4>
  <p className="text-xs text-console-muted">Retrieve a supplier quote and publish reviewed NGN prices. Prices below cost are rejected.</p>
  <form onSubmit={read} className="space-y-2">
   <label className="block text-xs">Available sample domain<input name="domain" placeholder="example-name.com" required className={field}/></label>
   <CredentialInput label="Password" name="password"  required autoComplete="current-password" className={field}/>
   <AuthenticatorInput name="totp" label="Authenticator"/>
   <button type="submit" disabled={working} className="min-h-11 rounded-lg border px-3 text-xs">Read live supplier rates</button>
  </form>
  {quote?<form onSubmit={publish} className="space-y-2">
   <p className="text-xs">Supplier {quote.tld}: registration {quote.availability.registration_cost}, renewal {quote.availability.renewal_cost}, transfer {quote.availability.transfer_cost??"unavailable"} {quote.availability.currency}. Quote expires {new Date(quote.expires_at).toLocaleTimeString()}.</p>
   {quote.availability.currency!=="NGN"?<label className="block text-xs">NGN per supplier currency unit<input name="fx" required inputMode="decimal" className={field}/></label>:null}
   <label className="block text-xs">Registration price (NGN)<input name="registration" required inputMode="decimal" className={field}/></label>
   <label className="block text-xs">Renewal price (NGN)<input name="renewal" required inputMode="decimal" className={field}/></label>
   <CredentialInput label="Password" name="password"  required autoComplete="current-password" className={field}/>
   <AuthenticatorInput name="totp" label="Fresh authenticator"/>
   <button type="submit" disabled={working} className="min-h-11 rounded-lg border px-3 text-xs">Publish supplier-bound rates</button>
  </form>:null}
  {message?<p role={failed?"alert":"status"} className="text-xs">{message}</p>:null}
 </div>
}

function RegistrarReauthorization({connection}:{connection:DraftConnection}){
 const [busy,setBusy]=useState(false),[message,setMessage]=useState("");
 async function submit(e:FormEvent<HTMLFormElement>){e.preventDefault();if(busy)return;const form=e.currentTarget,f=new FormData(form),body={domain_public_id:String(f.get("domain")||"").trim(),confirm_password:String(f.get("password")||""),totp_code:String(f.get("totp")||"")};form.reset();setBusy(true);setMessage("");try{const r=await api.post<{domain:string;credential_version:number;state:string}>("/providers/connections/"+encodeURIComponent(connection.id)+"/registrar-reauthorize/",body);setMessage(r.domain+" reauthorized for credential version "+r.credential_version+".");}catch{setMessage("Reauthorization refused. Confirm the same supplier account, current approved policy and no uncertain operation.");}finally{setBusy(false)}}
 const field="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3 text-sm";
 return <form onSubmit={submit} className="mt-3 space-y-2 rounded-lg border border-console-line p-3"><h4 className="text-sm font-medium">Reauthorize existing domain after key rotation</h4><p className="text-xs text-console-muted">Verify an existing domain after key rotation. Republish current TLD rates before renewal.</p><label className="block text-xs">Domain public UUID<input name="domain" required maxLength={36} className={field}/></label><CredentialInput label="Current password" name="password" required  autoComplete="current-password" className={field}/><AuthenticatorInput name="totp" label="Authenticator"/><button disabled={busy} className="min-h-11 rounded-lg border px-3 text-xs">Verify and reauthorize</button>{message?<p role="status" className="text-xs">{message}</p>:null}</form>
}
