"use client";
import {useEffect,useState,type FormEvent} from "react";
import {ShieldCheck,ShieldAlert,KeyRound,CheckCircle2} from "lucide-react";
import {api} from "@/lib/api/client";
import type {Integration} from "./catalog";
import {ProviderVaultEnrollment,type VaultSecurityStatus} from "./ProviderVaultEnrollment";

type FieldKind="url"|"name"|"domain"|"identifier"|"public_ip";
type ProviderSchema={key:string;name:string;fields:Record<string,FieldKind>;
 secret_fields:string[];enabled_for_execution:false;supports_verification?:boolean};
type SavedDraft={id:string;label:string;state:"draft";credential_version:number;execution_enabled:false};
const labelFor=(value:string)=>({account_id:"Account ID",zone_id:"Zone ID",api_token:"API token",client_id:"Client ID",api_key:"API key",secret_key:"Secret key",server_ip:"Public server IP"} as Record<string,string>)[value]??value.replaceAll("_"," ").replace(/\b\w/g,letter=>letter.toUpperCase());
const cloudflareHelp:Record<string,string>={
 account_id:"Cloudflare → Account Home → Copy Account ID.",
 zone_id:"Cloudflare → Select your domain → Overview → API → Zone ID.",
 api_token:"Paste your dedicated token with Zone Read and DNS Read for this domain. Do not use the Token ID, example command, or a DNS Edit token."
};
function validSchema(value:unknown,slug:string):ProviderSchema|null{
 if(!value||typeof value!=="object"||Array.isArray(value))return null;
 const r=value as Record<string,unknown>;
 if(!Array.isArray(r.integrations)||r.execution_enabled!==false)return null;
 const match=r.integrations.find(v=>v&&typeof v==="object"&&(v as Record<string,unknown>).key===slug) as ProviderSchema|undefined;
 if(!match||!match.fields||typeof match.fields!=="object"||Array.isArray(match.fields)||
   !Array.isArray(match.secret_fields)||match.enabled_for_execution!==false ||
   Object.keys(match.fields).length>6||match.secret_fields.length>3||
   !Object.values(match.fields).every(k=>["url","name","domain","identifier","public_ip"].includes(k))||
   !match.secret_fields.every(k=>typeof k==="string"&&/^[a-z_]{1,40}$/.test(k)))return null;
 return match;
}
function errorText(){return "We couldn’t save this connection. Check the details, your account password and the current authenticator code.";}
export function SecureConnectionSetup({item,onSaved}:{item:Integration;onSaved:()=>void}){
 const [schema,setSchema]=useState<ProviderSchema|null>(null);
 const [security,setSecurity]=useState<VaultSecurityStatus|null>(null);
 const [state,setState]=useState<"loading"|"ready"|"unauthorized"|"unavailable">("loading");
 const [working,setWorking]=useState(false);
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");
 const [securityRevision,setSecurityRevision]=useState(0);
 useEffect(()=>{
  let active=true;
  setState("loading");setSchema(null);setSecurity(null);setError("");
  void Promise.all([
   api.get<unknown>("/providers/connections/schemas/"),
   api.get<VaultSecurityStatus>("/providers/security/stepup/")
  ]).then(([spec,result])=>{
   if(!active)return;
   setSchema(validSchema(spec,item.slug));
   if(typeof result.verified!=="boolean"||typeof result.credential_submission_available!=="boolean"||
     result.provider_execution_enabled!==false)throw Error("Invalid security response");
   setSecurity(result);setState("ready");
  }).catch(e=>{if(active)setState(e?.status===403?"unauthorized":"unavailable");});
  return()=>{active=false;};
 },[item.slug,securityRevision]);
 async function save(e:FormEvent<HTMLFormElement>){
  e.preventDefault();if(working||!schema||!security?.verified||!security.credential_submission_available||
    !security.approved_draft_adapters?.includes(item.slug))return;
  const form=e.currentTarget,fields=new FormData(form);
  const public_settings:Record<string,string>={},secrets:Record<string,string>={};
  for(const key of Object.keys(schema.fields))public_settings[key]=String(fields.get("pub_"+key)||"");
  for(const key of schema.secret_fields)secrets[key]=String(fields.get("sec_"+key)||"");
  const payload={adapter_key:item.slug,label:String(fields.get("label")||""),
   environment:String(fields.get("environment")||""),public_settings,secrets,
   confirm_password:String(fields.get("confirm_password")||""),
   totp_code:String(fields.get("totp_code")||"")};
  form.reset();setWorking(true);setError("");setNotice("");
  try{
   const result=await api.post<SavedDraft>("/providers/connections/",payload);
   if(!result||result.state!=="draft"||result.execution_enabled!==false||
      typeof result.id!=="string")throw Error("Invalid storage receipt");
   setNotice(schema.supports_verification ? "Connection saved securely. Select Verify access." : "Credentials saved securely. Provider verification is pending.");
   onSaved();
  }catch{setError(errorText());}
  finally{setWorking(false);}
 }
 if(state==="loading")return <p role="status" className="text-xs text-console-muted">Checking secure setup permissions…</p>;
 if(state==="unauthorized")return <p className="rounded-xl border border-console-line p-3 text-xs text-console-muted">This action requires a verified Super Admin account. Ordinary Admin and Staff accounts cannot see or change supplier credentials.</p>;
 if(state==="unavailable"||!security)return <p role="status" className="rounded-xl border border-amber-200 p-3 text-xs text-amber-800">Secure credential setup cannot be verified. No credentials have been submitted.</p>;
 if(!schema)return <p role="status" className="rounded-xl border border-console-line p-3 text-xs text-console-muted">
  {item.slug==="paystack"?"The connected API does not advertise the Paystack credential form. Check that the Console and API are on the current release.":"This connection requires its provider-specific setup flow."}
 </p>;
 const missing = Object.entries(security.readiness_checks??{}).filter(([,ready])=>!ready).map(([key])=>({
  authenticator_verified:"Verify your authenticator",vault_custody_verified:"Vault key custody",
  writes_enabled:"Vault writes",production_vault_approved:"Production vault approval",
  production_mode:"Production API mode",database_ready:"Vault database and audit schema",
  encryption_and_audit_keys_ready:"Encryption and audit keys",
 } as Record<string,string>)[key]??key);
 const fieldStyle="min-h-11 w-full rounded-lg border border-console-line bg-white px-3 py-2 text-sm text-console-ink focus-visible:outline-2 focus-visible:outline-console-primary";
 return <section aria-label="Secure connection setup" className="rounded-xl border border-console-line p-4">
  <div className="flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-console-primary" aria-hidden="true"/><h3 className="text-sm font-medium">Connect your provider account</h3></div>
  <p className="mt-2 text-xs leading-5 text-console-muted">Enter the details from your provider dashboard. Your API key is encrypted and will not be shown again after saving. Saving does not change provider settings or place orders.</p>
  {!security.credential_submission_available?<div role="status" className="mt-3 rounded-lg bg-amber-50 p-3 text-xs leading-5 text-amber-900">
    <ShieldAlert className="mr-1 inline h-4 w-4" aria-hidden="true"/>
    Secure connection setup is not available yet. {missing.length ? `Pending: ${missing.join(", ")}.` : "Review vault readiness."}
   </div>:null}
  {security.verified&&security.credential_submission_available&&
    !security.approved_draft_adapters?.includes(item.slug)?<p role="status" className="mt-3 rounded-lg border border-amber-200 p-3 text-xs text-amber-900">
      Connections for this provider are not available yet. Please complete provider approval first.
    </p>:null}
  {!security.verified?<ProviderVaultEnrollment initialStatus={security}
    embedded onVerified={()=>setSecurityRevision(v=>v+1)}/>:null}
  {security.credential_submission_available&&security.verified&&security.approved_draft_adapters?.includes(item.slug)?<form onSubmit={save} autoComplete="off" className="mt-4 space-y-3">
   <div className="grid gap-3 sm:grid-cols-2">
    <label className="block text-xs">Connection name
     <input name="label" required minLength={2} maxLength={120} placeholder={item.slug==="cloudflare-dns"?"Octalve DNS — octalve.com":"e.g. Main business account"} className={fieldStyle}/></label>
    <label className="block text-xs">Account type
     <select name="environment" required className={fieldStyle} defaultValue={["cloudflare-dns","spaceship","dynadot"].includes(item.slug)?"live":"test"}>
      {!["spaceship","dynadot"].includes(item.slug)?<option value="test">Test account</option>:null}<option value="live">Live account</option>
     </select></label>
   </div>
   {Object.entries(schema.fields).map(([key,kind])=><label key={key} className="block text-xs">{labelFor(key)}
     <input name={"pub_"+key} type={kind==="url"?"url":"text"} required maxLength={220}
      placeholder={kind==="url"?"https://panel.example.com":kind==="public_ip"?(key==="client_ip"?"Whitelisted outbound IPv4":"Public IPv4 or IPv6 address"):undefined} spellCheck={false}
      autoCapitalize="off" autoComplete="off" className={fieldStyle}/>
       {kind==="public_ip"?<span className="mt-1 block text-xs text-console-muted">{key==="client_ip"?"Enter the fixed public IPv4 address of the worker making Namecheap requests. Allowlist it in Namecheap first.":"Use the fixed public IP assigned to this panel. Octalve validates the panel hostname’s TLS certificate."}</span>:null}
       {item.slug==="cloudflare-dns"&&cloudflareHelp[key]?<span className="mt-1 block text-xs leading-5 text-console-muted">{cloudflareHelp[key]}</span>:null}
    </label>)}
   {schema.secret_fields.map(key=><label key={key} className="block text-xs"><KeyRound className="mr-1 inline h-3.5 w-3.5" aria-hidden="true"/>{labelFor(key)}
     <input name={"sec_"+key} type="password" required minLength={key==="client_secret"?32:key==="registry_password"?6:12}
      maxLength={4096} autoComplete="off" spellCheck={false} className={fieldStyle}/>
     {item.slug==="paystack"&&key==="secret_key"?<span className="mt-1 block text-xs text-console-muted">
      Enter the secret key for the account type selected above.
     </span>:null}
     {item.slug==="cloudflare-dns"&&cloudflareHelp[key]?<span className="mt-1 block text-xs leading-5 text-console-muted">{cloudflareHelp[key]}</span>:null}
    </label>)}
   <div className="rounded-lg bg-slate-50 p-3 text-xs text-console-muted">Confirm this connection with your Octalve Cloud password and a fresh six-digit code from your authenticator app.</div>
   <label className="block text-xs">Octalve Cloud account password<input name="confirm_password" type="password" required autoComplete="off" className={fieldStyle}/></label>
   <label className="block text-xs">Fresh authenticator code<input name="totp_code" inputMode="numeric" maxLength={6} pattern="[0-9]{6}" required autoComplete="one-time-code" className={fieldStyle}/></label>
   <button type="submit" disabled={working} className="min-h-11 w-full rounded-lg bg-console-primary px-3 text-sm font-medium text-white disabled:opacity-50">
    {working?"Saving connection…":"Save connection securely"}</button>
  </form>:null}
  {error?<p role="alert" className="mt-3 text-xs text-rose-700"><ShieldAlert className="mr-1 inline h-4 w-4" aria-hidden="true"/>{error}</p>:null}
  {notice?<p role="status" className="mt-3 flex items-start gap-2 text-xs text-emerald-700"><CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true"/>{notice}</p>:null}
 </section>;
}
