"use client";
import {useEffect,useState} from "react";
import {FileText,ExternalLink,Download} from "lucide-react";
import {DashboardShell} from "@/components/layout/DashboardShell";
import {DashboardPage} from "@/components/layout/DashboardPage";
import {Panel} from "@/components/design-system/Panel";
import {ActionLink} from "@/components/design-system/ActionLink";
import {api} from "@/lib/api/client";

type InvoiceTemplate={id:string;label:string;version:number;is_default:boolean;mode:"read_only";preview_path:string};
type Catalogue={templates:InvoiceTemplate[];editing_enabled:boolean;historical_snapshots_ready:boolean;issuance_mode:string};
const publicPrefix="/api/cloud";
function previewLink(template:InvoiceTemplate):string|null{
 return ["template_01","template_02"].includes(template.id)&&
  template.preview_path==="/billing/invoices/template-preview/?template_id="+template.id?publicPrefix+template.preview_path:null;
}
export function AdminInvoiceTemplateStudio(){
 const [catalog,setCatalog]=useState<Catalogue|null>(null),[selected,setSelected]=useState(""),[state,setState]=useState("unpaid");
 const [status,setStatus]=useState<"loading"|"ready"|"error">("loading"),[pdf,setPdf]=useState(""),[error,setError]=useState(false);
 useEffect(()=>{let alive=true;api.get<Catalogue>("/billing/invoices/templates/").then(data=>{
  if(!alive)return;if(!data||!Array.isArray(data.templates)||data.editing_enabled!==false)throw new Error("Invalid template catalogue");
  setCatalog(data);setSelected((data.templates.find(t=>t.is_default)??data.templates[0])?.id??"");setStatus("ready");
 }).catch(()=>{if(alive)setStatus("error");});return()=>{alive=false;};},[]);
 const template=catalog?.templates.find(t=>t.id===selected);
 const path=template?previewLink(template):null;
 const link=path?path+"&status="+state:null;
 useEffect(()=>{
  setPdf("");setError(false);if(!link)return;
  const controller=new AbortController();let objectUrl="";
  void fetch(link,{credentials:"same-origin",cache:"no-store",signal:controller.signal}).then(async r=>{
   if(!r.ok||!r.headers.get("content-type")?.toLowerCase().startsWith("application/pdf"))throw new Error("Invalid PDF response");
   const blob=await r.blob();if(blob.size>10*1024*1024||controller.signal.aborted)throw new Error("Invalid PDF");
   objectUrl=URL.createObjectURL(blob);setPdf(objectUrl);
  }).catch(()=>{if(!controller.signal.aborted)setError(true);});
  return()=>{controller.abort();if(objectUrl)URL.revokeObjectURL(objectUrl);};
 },[link]);
 return <DashboardShell role="admin" title="Invoice Studio" description="Review approved billing document layouts.">
  <DashboardPage eyebrow="Operations" title="Invoice Studio" description="Preview the same PDF renderer used for customer invoices.">
   <nav className="mb-4 flex flex-wrap items-center gap-5 border-b border-console-line" aria-label="Communications studio">
    <a href="/admin/settings/notifications" className="px-1 py-3 text-sm font-medium text-console-muted hover:text-console-primary">Email templates</a>
    <span className="border-b-2 border-console-primary px-1 py-3 text-sm font-medium text-console-primary">Invoice Studio</span>
    <ActionLink href="/admin/billing/invoices" variant="outline">Invoices</ActionLink>
    <ActionLink href="/admin/settings/invoices" variant="outline">Invoice policies</ActionLink>
   </nav>
   {status==="loading"?<Panel><p role="status" className="text-sm text-console-muted">Loading invoice designs…</p></Panel>:null}
   {status==="error"?<Panel><p role="alert" className="text-sm text-rose-700">Invoice templates could not be loaded.</p></Panel>:null}
   {status==="ready"&&catalog?<div className="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1fr)_280px]">
    <section className="overflow-hidden rounded-xl border border-console-line bg-slate-50">
     <div className="flex flex-wrap items-center justify-between gap-2 border-b border-console-line bg-white p-4"><div><h2 className="flex items-center gap-2 text-sm font-medium"><FileText className="h-4 w-4 text-console-primary"/>A4 invoice preview</h2><p className="mt-1 text-xs text-console-muted">Fictional example — not an issued invoice</p></div>
      {link?<a href={link} rel="noopener noreferrer" target="_blank" className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-console-line px-3 text-sm"><ExternalLink className="h-4 w-4"/>Open PDF</a>:null}
     </div>
     <div className="p-2 sm:p-4">{pdf?<iframe key={pdf} src={pdf+"#toolbar=0&navpanes=0"} title="Invoice document preview" className="h-[70vh] min-h-[400px] w-full rounded-lg border border-console-line bg-white"/>:error?<p role="alert" className="p-6 text-sm text-rose-700">The preview could not be displayed. Open the PDF to view it.</p>:<p role="status" className="p-6 text-sm text-console-muted">Rendering invoice…</p>}</div>
    </section>
    <Panel className="space-y-5">
     <h2 className="text-base font-medium">Document settings</h2>
     <label className="block text-xs font-medium text-console-muted">Design<select value={selected} onChange={e=>setSelected(e.target.value)} className="mt-2 min-h-11 w-full rounded-lg border border-console-line bg-white px-3 text-sm">{catalog.templates.map(t=><option key={t.id} value={t.id}>{t.label}{t.is_default?" (current)":""}</option>)}</select></label>
     <label className="block text-xs font-medium text-console-muted">Preview status<select value={state} onChange={e=>setState(e.target.value)} className="mt-2 min-h-11 w-full rounded-lg border border-console-line bg-white px-3 text-sm"><option value="unpaid">Unpaid</option><option value="paid">Paid</option><option value="overdue">Overdue</option></select></label>
     {selected==="template_02"?<div><p className="mb-2 text-xs font-medium text-console-muted">Brand accent</p><div className="flex h-2 overflow-hidden rounded"><span className="w-1/4 bg-[#E31625]"/><span className="w-1/4 bg-[#0066E0]"/><span className="w-1/4 bg-[#29BE3C]"/><span className="w-1/4 bg-[#FE8022]"/></div><p className="mt-3 text-xs font-medium text-console-muted">Footer</p><p className="mt-1 text-sm">Advancing businesses for greater growth.</p></div>:null}
     <p className="rounded-lg bg-slate-50 p-3 text-xs leading-5 text-console-muted">Preview changes never modify customer invoices or settlements. Earlier invoices retain their assigned layout.</p>
     {pdf?<a href={pdf} download="Octalve-Cloud-Invoice-Preview.pdf" className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-lg bg-console-primary px-3 text-sm font-medium text-white"><Download className="h-4 w-4"/>Download preview</a>:null}
    </Panel>
   </div>:null}
  </DashboardPage>
 </DashboardShell>;
}
