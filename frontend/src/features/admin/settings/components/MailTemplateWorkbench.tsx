"use client";
import {useEffect,useMemo,useState,useRef} from "react";
import {Copy,History,MailCheck,Plus,Save,Search,Monitor,Smartphone,RefreshCw} from "lucide-react";
import {api} from "@/lib/api/client";

type Values={name:string;category:string;subject:string;body_text:string;heading:string;preheader:string;cta_label:string;is_active:boolean};
type Template=Values&{id:number;key:string;is_system:boolean;revision:string;event_connected:boolean;variables:string[]};
type Preview={subject:string;body_text:string;body_html:string};
type SenderReadiness={primary:string;fallback:string;outbound_enabled:boolean;status:string;
 senders:{key:string;label:string;guide:string;live_verified:boolean;sending_enabled:boolean;draft_connections:number}[]};
type Outbox={counts:Record<string,number>;sender_ready:boolean;message:string;
 results:{id:number;recipient:string;subject:string;status:string;delivery_state?:string;attempts:number;created_at:string;provider:string}[]};
type Revision={id:number;revision:number;created_at:string;snapshot:Partial<Values>};
const categories:Record<string,string>={auth:"Account & security",billing:"Orders & billing",domains:"Domains",provisioning:"Services",support:"Support",system:"System",marketing:"Marketing"};
const blank:Values={name:"",category:"billing",subject:"",body_text:"",heading:"",preheader:"",cta_label:"",is_active:false};
const endpoint="/settings/console-mail/templates/";
const field="mt-1 w-full rounded-lg border border-console-line bg-white px-3 py-2.5 text-sm";
const button="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-console-line bg-white px-3 text-sm font-medium disabled:opacity-50";
const primary="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-console-primary px-4 text-sm font-medium text-white disabled:opacity-50";
const labels:Record<string,string>={name:"Template name",subject:"Subject",heading:"Email heading",preheader:"Inbox preview text",cta_label:"Button label"};
function editable(t:Template):Values{return {name:t.name,category:t.category,subject:t.subject,body_text:t.body_text,heading:t.heading,preheader:t.preheader,cta_label:t.cta_label,is_active:t.is_active};}
export function MailTemplateWorkbench(){
 const [items,setItems]=useState<Template[]>([]),[selected,setSelected]=useState<number|null>(null),[values,setValues]=useState<Values>(blank);
 const [variables,setVariables]=useState<string[]>([]),[filter,setFilter]=useState(""),[outbox,setOutbox]=useState<Outbox|null>(null),[senders,setSenders]=useState<SenderReadiness|null>(null);
 const [busy,setBusy]=useState(true),[saving,setSaving]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const [preview,setPreview]=useState<Preview|null>(null),[previewError,setPreviewError]=useState(""),[previewBusy,setPreviewBusy]=useState(false);
 const [history,setHistory]=useState<Revision[]>([]),[historyOpen,setHistoryOpen]=useState(false),[mobile,setMobile]=useState(false),[tab,setTab]=useState<"templates"|"delivery">("templates");
 const body=useRef<HTMLTextAreaElement>(null);
 const current=items.find(t=>t.id===selected);
 const visible=useMemo(()=>items.filter(t=>[t.name,t.subject,t.category].some(v=>v.toLowerCase().includes(filter.toLowerCase()))),[items,filter]);
 const dirty=JSON.stringify(values)!==JSON.stringify(current?editable(current):blank);
 function choose(t:Template|null){
  setSelected(t?.id??null);setValues(t?editable(t):blank);setPreview(null);setPreviewError("");setHistory([]);setHistoryOpen(false);setNotice("");setError("");
 }
 async function refreshDelivery(){try{
  const [queue,status]=await Promise.all([api.get<Outbox>("/settings/console-mail/outbox/"),api.get<SenderReadiness>("/settings/console-mail/senders/")]);setOutbox(queue);setSenders(status);
 }catch{setError("Delivery status could not be loaded.");}}
 useEffect(()=>{let alive=true;type Catalogue={results:Template[];variables:Record<string,string>;missing_defaults?:number};
 api.get<Catalogue>(endpoint).then(async data=>{
  if(alive&&data.missing_defaults){await api.post(endpoint+"bootstrap/",{});data=await api.get<Catalogue>(endpoint);}
  if(!alive)return;setItems(data.results);setVariables(Object.keys(data.variables));const first=data.results.find(t=>t.key==="welcome")??data.results[0];if(first)choose(first);
 }).catch(()=>{if(alive)setError("Email templates could not be loaded.");}).finally(()=>{if(alive)setBusy(false);});
 void refreshDelivery();return()=>{alive=false;};},[]);
 useEffect(()=>{
  if(busy||!values.subject.trim()||!values.body_text.trim()||!values.name.trim()){setPreview(null);setPreviewBusy(false);return;}
  let active=true;setPreviewBusy(true);setPreviewError("");
  const timer=setTimeout(()=>{void api.post<Preview>(current?endpoint+current.id+"/preview/":endpoint+"preview/",values)
   .then(data=>{if(active){setPreview(data);setPreviewError("");}})
   .catch(()=>{if(active){setPreview(null);setPreviewError("Review the message and personalization fields to preview it.");}})
   .finally(()=>{if(active)setPreviewBusy(false);});},350);
  return()=>{active=false;clearTimeout(timer);};
 },[current?.id,values,busy]);
 function switchTemplate(t:Template|null){if(dirty&&!window.confirm("Discard unsaved template changes?"))return;choose(t);}
 async function save(){
  if(saving)return;setSaving(true);setError("");setNotice("");
  try{const result=current?await api.patch<Template>(endpoint+current.id+"/",{revision:current.revision,...values}):await api.post<Template>(endpoint,values);
   setItems(rows=>[...rows.filter(t=>t.id!==result.id),result]);choose(result);setNotice("Template saved. Existing queued messages are unchanged.");
  }catch{setError("Template not saved. Reload if another administrator changed it, or review your fields.");}
  finally{setSaving(false);}
 }
 async function activateConnected(){
  if(saving||dirty||!window.confirm("Enable connected transactional templates? No email is sent by this action. Future eligible events and due reminders will use the configured delivery worker."))return;
  setSaving(true);setError("");setNotice("");
  try{const result=await api.post<{activated:Template[];skipped:string[]}>(endpoint+"activate-connected/",{confirm:true});
   setItems(rows=>rows.map(t=>result.activated.find(a=>a.id===t.id)??t));
   const updated=result.activated.find(t=>t.id===selected);if(updated)setValues(editable(updated));
   setNotice(result.activated.length+" connected templates enabled."+(result.skipped.length?" "+result.skipped.length+" require content correction.":""));
  }catch{setError("Templates could not be enabled.");}finally{setSaving(false);}
 }
 async function sendTest(){
  if(!current||saving||dirty||!window.confirm("Send this saved email using the live sender to your own verified Super Admin address? No customer will be contacted."))return;
  setSaving(true);setError("");setNotice("");
  try{const result=await api.post<{recipient:string;status:string}>(endpoint+current.id+"/self-test/",{confirm:true});
   setNotice("Test email "+(result.status==="sent"?"accepted by sender":result.status.replaceAll("_"," "))+" for "+result.recipient+". Check Delivery history for confirmed delivery.");void refreshDelivery();
  }catch{setError("Test not queued. Check your verified administrator email, activated live sender and hourly test limit.");}
  finally{setSaving(false);}
 }
 async function duplicate(){if(!current||saving)return;setSaving(true);try{
  const result=await api.post<Template>(endpoint+current.id+"/duplicate/",{});setItems(rows=>[...rows,result]);choose(result);setNotice("Inactive copy created.");
 }catch{setError("Could not duplicate the template.");}finally{setSaving(false);}}
 async function showHistory(){if(!current)return;try{const data=await api.get<{revisions:Revision[]}>(endpoint+current.id+"/history/");setHistory(data.revisions);setHistoryOpen(true);}catch{setError("Could not load revision history.");}}
 function restore(r:Revision){setValues(v=>({...v,...Object.fromEntries(Object.entries(r.snapshot).filter(([key,value])=>key in blank&&(key==="is_active"?typeof value==="boolean":typeof value==="string")))}));setHistoryOpen(false);setNotice("Revision loaded for review. Save to publish a new revision.");}
 function insert(token:string){const el=body.current;const a=el?.selectionStart??values.body_text.length,b=el?.selectionEnd??a;setValues(v=>({...v,body_text:v.body_text.slice(0,a)+"{{"+token+"}}"+v.body_text.slice(b)}));el?.focus();}
 // HTML is generated exclusively by the backend from escaped text. The frame
 // has no scripts, origin access, forms or top navigation; preview uses a local
 // bundled image, so it has no dependency on external resources.
 const srcDoc=preview?.body_html?.replace("<head>",'<head><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">');
 return <div className="min-w-0 space-y-4 xl:col-span-3">
  <nav className="flex flex-wrap items-center gap-5 border-b border-console-line" aria-label="Communications studio">
   <button type="button" onClick={()=>setTab("templates")} className={"border-b-2 px-1 py-3 text-sm font-medium "+(tab==="templates"?"border-console-primary text-console-primary":"border-transparent text-console-muted")}>Email templates</button>
   <a href="/admin/invoice-designer" className="px-1 py-3 text-sm font-medium text-console-muted hover:text-console-primary">Invoice Studio</a>
   <button type="button" onClick={()=>{setTab("delivery");void refreshDelivery();}} className={"border-b-2 px-1 py-3 text-sm font-medium "+(tab==="delivery"?"border-console-primary text-console-primary":"border-transparent text-console-muted")}>Delivery history</button>
   <a href="/admin/settings/mail" className="px-1 py-3 text-sm text-console-muted">Sender settings</a>
   {tab==="templates"&&items.some(t=>t.event_connected&&t.is_system&&!t.is_active)?<button type="button" onClick={()=>void activateConnected()} disabled={busy||saving||dirty} className={button+" ml-auto"}>Enable connected templates</button>:null}
  </nav>
  {error?<p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>:null}
  {notice?<p role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{notice}</p>:null}
  {tab==="templates"?<section className="grid min-w-0 overflow-hidden rounded-xl border border-console-line bg-white lg:grid-cols-[minmax(165px,0.8fr)_minmax(0,2fr)] 2xl:grid-cols-[215px_minmax(0,1fr)_295px]">
   <aside className="min-w-0 border-b border-console-line lg:border-b-0 lg:border-r">
    <div className="flex items-center justify-between gap-2 p-4"><h2 className="text-sm font-medium">Templates <span className="ml-1 text-xs text-console-muted">{items.length}</span></h2><button type="button" title="New template" aria-label="New template" onClick={()=>switchTemplate(null)} className="rounded-lg border border-console-line p-2"><Plus className="h-4 w-4"/></button></div>
    <div className="relative mx-3 mb-2"><Search className="absolute left-3 top-3 h-4 w-4 text-console-muted"/><input aria-label="Search templates" placeholder="Search templates" value={filter} onChange={e=>setFilter(e.target.value)} className="min-h-10 w-full rounded-lg border border-console-line bg-slate-50 pl-9 pr-2 text-sm"/></div>
    <div className="max-h-[18rem] overflow-y-auto px-2 pb-3 lg:max-h-[48rem]">
     {busy?<p className="p-3 text-sm text-console-muted">Loading templates…</p>:null}
     {Object.entries(categories).map(([key,label])=>{const group=visible.filter(t=>t.category===key);return group.length?<div key={key}>
      <h3 className="px-3 pb-1 pt-4 text-[10px] font-medium uppercase tracking-wider text-console-muted">{label}</h3>
      {group.map(t=><button key={t.id} type="button" aria-pressed={selected===t.id} onClick={()=>switchTemplate(t)} className={"flex w-full items-start gap-2 rounded-lg px-3 py-2.5 text-left text-sm "+(selected===t.id?"bg-blue-50 text-console-primary":"hover:bg-slate-50")}>
       <span className={"mt-1.5 h-2 w-2 shrink-0 rounded-full "+(t.event_connected&&t.is_active?"bg-emerald-500":"bg-slate-300")}/><span className="min-w-0 break-words">{t.name}<span className="block text-[11px] text-console-muted">{t.event_connected?(t.is_active?"Active":"Inactive"):"No automated event"}</span></span>
      </button>)}</div>:null;})}
     {!busy&&!visible.length?<p className="p-3 text-sm text-console-muted">No matching templates.</p>:null}
    </div>
   </aside>
   <section className="min-w-0 bg-slate-50">
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-console-line bg-white p-4">
     <div><h2 className="text-sm font-medium">{current?.name||"New template"}</h2><p className="mt-1 text-xs text-console-muted">Customer email preview</p></div>
     <div className="flex gap-1"><button type="button" aria-pressed={!mobile} onClick={()=>setMobile(false)} className={button+(!mobile?" !border-blue-300 !bg-blue-50 !text-console-primary":"")}><Monitor className="h-4 w-4"/>Desktop</button><button type="button" aria-pressed={mobile} onClick={()=>setMobile(true)} className={button+(mobile?" !border-blue-300 !bg-blue-50 !text-console-primary":"")}><Smartphone className="h-4 w-4"/>Mobile</button></div>
    </div>
    <div className="m-3 rounded-lg border border-console-line bg-white p-3 text-xs sm:m-4">
     <p className="mb-2 text-console-muted">From <span className="ml-3 text-console-ink">Octalve Cloud</span></p><p className="break-words text-console-muted">Subject <span className="ml-2 text-console-ink">{preview?.subject||values.subject||"—"}</span></p><p className="mt-2 break-words text-console-muted">Preview <span className="ml-2 text-console-ink">{values.preheader||"—"}</span></p>
    </div>
    <div className="px-2 pb-4 sm:px-4">{previewBusy?<p role="status" className="mb-2 text-center text-xs text-console-muted">Updating preview…</p>:null}
     {previewError?<p role="alert" className="p-4 text-center text-sm text-rose-700">{previewError}</p>:null}
     {srcDoc?<iframe title="Customer email visual preview" sandbox="" referrerPolicy="no-referrer" srcDoc={srcDoc} className={"mx-auto block h-[43rem] w-full rounded-lg border border-console-line bg-white "+(mobile?"max-w-[360px]":"max-w-[640px]")}/>:!previewError&&!previewBusy?<p className="p-8 text-center text-sm text-console-muted">Enter template content to preview your email.</p>:null}
    </div>
   </section>
   <form onSubmit={e=>{e.preventDefault();void save();}} className="min-w-0 space-y-3 border-t border-console-line p-4 lg:col-span-2 2xl:col-span-1 2xl:border-l 2xl:border-t-0">
    <div className="flex justify-between gap-2"><h2 className="text-sm font-medium">Edit template</h2><button type="button" onClick={()=>choose(current??null)} className="text-xs text-console-primary">Reset</button></div>
    <div className="grid gap-3 lg:grid-cols-2 2xl:grid-cols-1">
     {(["name","subject","preheader","heading"] as const).map(k=><label key={k} className="block text-xs font-medium text-console-muted">{labels[k]}<input required={k==="name"||k==="subject"} maxLength={k==="name"?100:k==="heading"?140:200} value={values[k]} onChange={e=>setValues(v=>({...v,[k]:e.target.value}))} className={field}/></label>)}
     {!current?.is_system?<label className="block text-xs font-medium text-console-muted">Category<select value={values.category} onChange={e=>setValues(v=>({...v,category:e.target.value}))} className={field}>{Object.entries(categories).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>:null}
     <label className="block text-xs font-medium text-console-muted">Message<textarea ref={body} required rows={6} maxLength={12000} value={values.body_text} onChange={e=>setValues(v=>({...v,body_text:e.target.value}))} className={field}/></label>
     <label className="block text-xs font-medium text-console-muted">Button label<input maxLength={60} value={values.cta_label} onChange={e=>setValues(v=>({...v,cta_label:e.target.value}))} className={field}/></label>
    </div>
    <div><p className="mb-2 text-xs font-medium text-console-muted">Personalization</p><div className="flex flex-wrap gap-1">{(current?.variables??variables).map(k=><button key={k} type="button" onClick={()=>insert(k)} className="rounded border border-blue-100 bg-blue-50 px-2 py-1 font-mono text-[10px] text-console-primary">{k}</button>)}</div></div>
    {current?.event_connected?<label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={values.is_active} onChange={e=>setValues(v=>({...v,is_active:e.target.checked}))} className="h-4 w-4 accent-blue-600"/>Use for automated event</label>:<p className="rounded-lg bg-slate-50 p-3 text-xs text-console-muted">This template has no qualified automated trigger. Saving does not send a message.</p>}
    <button type="submit" disabled={saving||busy} className={primary+" w-full"}><Save className="h-4 w-4"/>{saving?"Saving…":"Save template"}</button>
    {current?<div className="flex flex-wrap gap-2"><button type="button" disabled={saving||dirty} onClick={()=>void sendTest()} className={button}><MailCheck className="h-4 w-4"/>Send test to me</button><button type="button" disabled={saving||dirty} onClick={()=>void duplicate()} className={button}><Copy className="h-4 w-4"/>Duplicate</button><button type="button" onClick={()=>void showHistory()} className={button}><History className="h-4 w-4"/>History</button></div>:null}
    {historyOpen?<div className="space-y-2 rounded-lg border border-console-line p-3"><h3 className="text-sm font-medium">Revision history</h3>{history.length?history.map(r=><div key={r.id} className="flex items-center justify-between gap-2 border-b border-console-line py-2 text-xs"><span>Revision {r.revision}<span className="block text-console-muted">{new Date(r.created_at).toLocaleString()}</span></span><button type="button" className="text-console-primary" onClick={()=>restore(r)}>Load</button></div>):<p className="text-xs text-console-muted">No saved revisions.</p>}</div>:null}
   </form>
  </section>:<div className="space-y-4">
   <section className="rounded-xl border border-console-line bg-white p-5"><div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-base font-medium">Email delivery providers</h2><a href="/admin/integrations" className={button}>Manage integrations</a></div>
    {senders?<div className="mt-4 grid gap-3 sm:grid-cols-2">{senders.senders.map(s=><div key={s.key} className="rounded-lg border border-console-line p-4"><div className="flex justify-between gap-2"><h3 className="text-sm font-medium">{s.label}</h3><span className="text-xs text-console-muted">{senders.primary===s.key?"Primary":senders.fallback===s.key?"Backup":""}</span></div><p className="mt-2 text-sm">{s.sending_enabled?"Delivery enabled":s.live_verified?"Verified · sending disabled":"Not verified"}</p><a href={s.guide} target="_blank" rel="noopener noreferrer" className="mt-2 block text-xs text-console-primary">Domain verification instructions</a></div>)}</div>:null}
   </section>
   <section className="rounded-xl border border-console-line bg-white p-5"><div className="flex items-center justify-between gap-3"><h2 className="inline-flex items-center gap-2 text-base font-medium"><MailCheck className="h-5 w-5 text-console-primary"/>Delivery queue</h2><button type="button" onClick={()=>void refreshDelivery()} className={button}><RefreshCw className="h-4 w-4"/>Refresh</button></div>
    {outbox?<><div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">{Object.entries(outbox.counts).map(([k,v])=><div key={k} className="rounded-lg bg-slate-50 p-3"><p className="text-xs capitalize text-console-muted">{k.replaceAll("_"," ")}</p><p className="mt-1 text-xl font-medium">{v}</p></div>)}</div>
     <div className="mt-4 overflow-x-auto"><table className="w-full min-w-[660px] text-left text-sm"><thead className="bg-slate-50 text-xs text-console-muted"><tr>{["Subject / recipient","Status","Provider","Attempts","Created"].map(k=><th key={k} className="p-3 font-medium">{k}</th>)}</tr></thead><tbody>{outbox.results.map(r=><tr key={r.id} className="border-b border-console-line"><td className="max-w-xs break-words p-3">{r.subject}<span className="block text-xs text-console-muted">{r.recipient}</span></td><td className="p-3 capitalize">{(r.delivery_state||r.status).replaceAll("_"," ")}</td><td className="p-3">{r.provider||"—"}</td><td className="p-3">{r.attempts}</td><td className="p-3 text-xs">{new Date(r.created_at).toLocaleString()}</td></tr>)}</tbody></table></div>
     {!outbox.results.length?<p className="p-5 text-center text-sm text-console-muted">No queued messages yet.</p>:null}<p className="mt-4 text-xs text-console-muted">{outbox.message}</p>
    </>:<p className="mt-4 text-sm text-console-muted">Delivery status is not available.</p>}
   </section>
  </div>}
 </div>;
}
