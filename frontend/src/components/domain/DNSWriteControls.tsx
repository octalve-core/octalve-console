"use client";
import {AuthenticatorInput} from "@/components/design-system/CredentialFields";
import {useEffect,useRef,useState,type FormEvent} from "react";
import {api} from "@/lib/api/client";
import {Plus,Pencil,Trash2,X,Search} from "lucide-react";
import {Panel} from "@/components/design-system/Panel";
import type {LiveDomainDNS} from "@/lib/api/endpoints";

type Access={state:string;domain:string;pending:boolean};
type Choice={id:string;label:string};
const kinds=["A","AAAA","CNAME","MX","TXT","CAA","SRV"];
const field="mt-1 min-h-11 w-full rounded-lg border border-console-line px-3 py-2 text-sm";
const button="min-h-11 rounded-lg bg-console-primary px-4 text-sm font-medium text-white disabled:opacity-50";
export function DNSWriteControls({domainId,domainName,live,admin=false,connections=[],onRefresh}:{domainId:string;domainName:string;live:LiveDomainDNS|null;admin?:boolean;connections?:Choice[];onRefresh?:()=>Promise<void>}){
 const [access,setAccess]=useState<Access|null>(null),[busy,setBusy]=useState(false),[message,setMessage]=useState(""),[error,setError]=useState(false);
 const [operation,setOperation]=useState("create"),[target,setTarget]=useState(""),[kind,setKind]=useState("A");
 const [search,setSearch]=useState(""),[editor,setEditor]=useState(false),[stale,setStale]=useState(false);
 const dialog=useRef<HTMLDialogElement>(null);
 useEffect(()=>{if(editor&&!dialog.current?.open)dialog.current?.showModal();},[editor]);
 const path="/domains/domains/"+encodeURIComponent(domainId)+"/";
 async function load(){
  const result=await api.get<Access>(path+"dns-write-access/");
  if(result.domain!==domainName||typeof result.pending!=="boolean")throw Error("Unexpected DNS authority");
  setAccess(result);
 }
 useEffect(()=>{let active=true;void api.get<Access>(path+"dns-write-access/").then(result=>{if(active&&result.domain===domainName)setAccess(result)}).catch(()=>{if(active)setAccess(null)});return()=>{active=false}},[path,domainName]);
 async function submit(event:FormEvent<HTMLFormElement>,action:string){
  event.preventDefault();if(busy)return;
  const form=event.currentTarget,fields=new FormData(form);
  const password=String(fields.get("password")||"");
  let input:Record<string,unknown>={confirm_password:password};
  if(action==="consent")input.accept=true;
  if(action==="approve"){input.connection_id=String(fields.get("connection")||"");input.totp_code=String(fields.get("totp")||"");}
  if(action==="revoke"&&admin)input.totp_code=String(fields.get("totp")||"");
  if(action==="mutate"){
   const existing=live?.records.find(row=>row.id===target);
   if(!writable||!live?.snapshot_sha256||(operation!=="create"&&!existing))return;
   const name=operation==="create"?String(fields.get("name")||""):existing!.name;
   const type=operation==="create"?kind:existing!.type;
   input={...input,operation,record_id:operation==="create"?null:target,
    record:operation==="delete"?null:{name,type,value:String(fields.get("value")||""),ttl:Number(fields.get("ttl")),priority:type==="MX"?Number(fields.get("priority")):null},
    snapshot_sha256:live.snapshot_sha256,confirm_name:String(fields.get("confirm_name")||"")};
  }
  if(action==="reconcile")input={};
  form.reset();setBusy(true);setMessage("");setError(false);
  try{
   const result=await api.post<{state:string}>(path+"dns-write/"+action+"/",input);
   setMessage(result.state==="confirmed"?"Record state confirmed by the provider. Public propagation is separate. Refresh this page before another operation.":result.state==="pending_verification"?"Outcome pending. Do not repeat the mutation. Use Check pending operation.":"DNS authorization updated.");
   await load();
   if(action==="mutate"||action==="reconcile"){setStale(true);setEditor(false);dialog.current?.close();if(onRefresh){await onRefresh();setStale(false);}}
  }catch{if(action==="mutate"||action==="reconcile")setStale(true);setError(true);setMessage("DNS operation could not be confirmed. Refresh authority and records before trying again.");}
  finally{setBusy(false)}
 }
 if(admin&&(!access||access?.state==="unavailable"))return null;
 const selected=live?.records.find(row=>row.id===target);
 const writable=!!access&&access?.state==="approved"&&!access?.pending&&!stale&&live?.state==="connected";
 const records=live?.state==="connected"?live.records.filter(row=>[row.name,row.type,row.value].join(" ").toLowerCase().includes(search.trim().toLowerCase())):[];
 function open(kind:string,id=""){setOperation(kind);setTarget(id);setKind("A");setMessage("");setError(false);setEditor(true);}
 const selectedKind=operation==="create"?kind:selected?.type;
 const confirmFields=<><label className="block text-sm">Current Console password<input className={field} name="password" type="password" required autoComplete="current-password"/></label>{admin&&<AuthenticatorInput name="totp" label="Authenticator code"/>}</>;
 return <Panel elevation="flat">
  <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-base font-medium text-console-ink">{admin?"Authoritative DNS changes":"DNS records"}</h2>{!admin&&writable?<button type="button" onClick={()=>open("create")} className={button+" inline-flex items-center gap-2"}><Plus className="size-4"/>Add record</button>:null}</div>
  <p className="mt-2 text-xs leading-5 text-console-muted">Protected, proxied and unsupported records are managed at the provider.</p>
  <p className="mt-2 text-sm">Write access: {access?.state?.replaceAll("_"," ")??"Unavailable"}</p>
  {message&&<p role={error?"alert":"status"} className="mt-3 text-sm">{message}</p>}
  {!admin&&["not_authorized","revoked"].includes(access?.state??"")&&!access?.pending&&<form className="mt-3 space-y-3" onSubmit={e=>void submit(e,"consent")}>{confirmFields}<button className={button} disabled={busy}>Request DNS write access</button></form>}
  {admin&&access?.state==="consented"&&<form className="mt-3 space-y-3" onSubmit={e=>void submit(e,"approve")}><label className="block text-sm">Separate saved zone-scoped write credential<select className={field} name="connection" defaultValue="" required><option value="" disabled>Choose write connection</option>{connections.map(c=><option key={c.id} value={c.id}>{c.label}</option>)}</select></label>{confirmFields}<button className={button} disabled={busy}>Approve DNS write access</button></form>}
  {!admin&&access?.state==="approved"&&access?.pending&&<form className="mt-3" onSubmit={e=>void submit(e,"reconcile")}><button className={button} disabled={busy}>Check pending operation</button></form>}
  {!admin&&live?.state==="connected"?<>
   <div className="mt-4 flex flex-wrap items-center justify-between gap-2"><label className="relative flex max-w-sm flex-1 items-center"><Search className="pointer-events-none absolute left-3 size-4 text-console-muted"/><input aria-label="Search DNS records" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Search records" className="min-h-11 w-full rounded-lg border border-console-line pl-9 pr-3 text-sm"/></label><span className="text-xs text-console-muted">{records.length} records</span>{stale&&onRefresh?<button type="button" className="text-sm text-console-primary" disabled={busy} onClick={async()=>{try{await onRefresh();await load();setStale(false)}catch{setMessage("Refresh unavailable.")}}}>Refresh records</button>:null}</div>
   <div className="mt-3 overflow-x-auto rounded-lg border border-console-line"><table className="w-full min-w-[640px] text-left text-sm"><thead className="bg-slate-50 text-xs text-console-muted"><tr>{["Type","Name","Content","TTL","Proxy","Actions"].map(label=><th key={label} scope="col" className="px-3 py-3 font-medium">{label}</th>)}</tr></thead><tbody className="divide-y divide-console-line">{records.map(row=><tr key={row.id}><td className="px-3 py-3 font-medium">{row.type}</td><td className="max-w-48 break-all px-3 py-3">{row.name}</td><td className="max-w-64 break-all px-3 py-3">{row.value}</td><td className="whitespace-nowrap px-3 py-3">{row.ttl===1?"Auto":row.ttl+"s"}</td><td className="whitespace-nowrap px-3 py-3">{row.proxied===true?"Proxied":row.proxied===false?"DNS only":"—"}</td><td className="px-3 py-3">{writable&&kinds.includes(row.type)&&row.proxied!==true?<div className="flex gap-1"><button type="button" aria-label={"Edit "+row.type+" "+row.name} onClick={()=>open("edit",row.id)} className="rounded border border-console-line p-2 text-console-primary"><Pencil className="size-4"/></button><button type="button" aria-label={"Delete "+row.type+" "+row.name} onClick={()=>open("delete",row.id)} className="rounded border border-console-line p-2 text-rose-700"><Trash2 className="size-4"/></button></div>:<span className="text-xs text-console-muted">Read only</span>}</td></tr>)}</tbody></table>{!records.length?<p className="p-6 text-center text-sm text-console-muted">No records found.</p>:null}</div>
  </>:null}
  {!admin&&editor?<dialog ref={dialog} onClose={()=>setEditor(false)} onCancel={e=>{if(busy)e.preventDefault()}} aria-labelledby="dns-editor-title" className="fixed inset-x-0 bottom-0 top-auto m-0 max-h-[90dvh] w-full max-w-none overflow-y-auto rounded-t-2xl bg-white p-5 text-console-ink shadow-xl backdrop:bg-slate-950/50 sm:inset-0 sm:m-auto sm:max-w-lg sm:rounded-2xl">
    <div className="flex items-center justify-between gap-2"><h3 id="dns-editor-title" className="text-lg font-medium">{operation==="create"?"Add DNS record":operation==="edit"?"Edit DNS record":"Delete DNS record"}</h3><button type="button" disabled={busy} aria-label="Close DNS editor" onClick={()=>dialog.current?.close()} className="rounded-lg border border-console-line p-2"><X className="size-5"/></button></div>
    <form className="mt-4 space-y-3" onSubmit={e=>void submit(e,"mutate")}>
     {operation==="create"?<><label className="block text-sm">Record name<input className={field} name="name" placeholder={"www."+domainName} required maxLength={253}/></label><label className="block text-sm">Type<select className={field} value={kind} onChange={e=>setKind(e.target.value)}>{kinds.map(k=><option key={k}>{k}</option>)}</select></label></>:<p className="break-all rounded-lg bg-slate-50 p-3 text-sm">{selected?.type} · {selected?.name}</p>}
     {operation!=="delete"&&(operation==="create"||selected)&&<div key={operation+target+kind} className="space-y-3"><label className="block text-sm">Content<input name="value" className={field} required maxLength={1024} defaultValue={selected?.value||""}/></label><label className="block text-sm">TTL (seconds; 1 = automatic)<input name="ttl" className={field} required type="number" min={1} max={86400} defaultValue={selected?.ttl||300}/></label>{selectedKind==="MX"&&<label className="block text-sm">Priority<input name="priority" className={field} required type="number" min={0} max={65535} defaultValue={selected?.priority??10}/></label>}</div>}
     <label className="block text-sm">Type the complete record name to confirm<input name="confirm_name" className={field} required maxLength={253} placeholder={selected?.name||domainName}/></label>{confirmFields}
     {message?<p role={error?"alert":"status"} className="text-sm">{message}</p>:null}<div className="flex justify-end gap-2"><button type="button" disabled={busy} className="min-h-11 rounded-lg border border-console-line px-4 text-sm" onClick={()=>dialog.current?.close()}>Cancel</button><button className={button} disabled={busy||!writable||operation!=="create"&&!selected}>{busy?"Saving…":operation==="delete"?"Delete record":"Save record"}</button></div>
    </form>
   </dialog>:null}
  {["approved","consented"].includes(access?.state??"")&&<details className="mt-4"><summary className="cursor-pointer text-sm text-rose-700">Revoke write access</summary><form className="mt-3 space-y-3" onSubmit={e=>void submit(e,"revoke")}>{confirmFields}<button className={button} disabled={busy}>Confirm revocation</button></form></details>}
 </Panel>
}
