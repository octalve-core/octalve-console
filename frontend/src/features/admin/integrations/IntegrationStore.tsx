"use client";
import {CloudLoader} from "@/components/shared-commerce/CloudLoader";
import Link from "next/link";
import {useEffect,useMemo,useRef,useState} from "react";
import {useRouter,useSearchParams} from "next/navigation";
import {Search} from "lucide-react";
import {DashboardShell} from "@/components/layout/DashboardShell";
import {DashboardPage} from "@/components/layout/DashboardPage";
import {catalog,categories} from "./catalog";
import {ProviderCard,providerStatus,connectionStatusLabels,type ConnectionStatus} from "./ProviderCard";
import {ProviderSideSheet} from "./ProviderSideSheet";
import {useConnectionOverview} from "./useConnectionOverview";
export function IntegrationStore(){
 const router=useRouter(),params=useSearchParams();
 const connectionOverview=useConnectionOverview();
 const [query,setQuery]=useState(""),[category,setCategory]=useState<string>("All");
 const [statusFilter,setStatusFilter]=useState<ConnectionStatus|"all">("all");
 const [sort,setSort]=useState<"status"|"name">("status");
 const opener=useRef<HTMLAnchorElement|null>(null);
 const requestedCategory=params.get("category");
 useEffect(()=>{if(requestedCategory&&categories.some(c=>c===requestedCategory))setCategory(requestedCategory);},[requestedCategory]);
 const slug=params.get("provider"),selected=catalog.find(item=>item.slug===slug);
 useEffect(()=>{if(slug&&!selected)router.replace("/admin/integrations",{scroll:false});},[slug,selected,router]);
 const visible=useMemo(()=>{const state=(slug:string)=>providerStatus(connectionOverview.connections.filter(c=>c.adapter_key===slug),connectionOverview.status);const rank={connected:0,pending:1,test:2,revoked:3,disconnected:4,unknown:5};return catalog.filter(item=>(statusFilter==="all"||state(item.slug)===statusFilter)&&(category==="All"||category===item.category)&&
  [item.name,item.summary,item.category,...item.capabilities].join(" ").toLowerCase().includes(query.trim().toLowerCase())).sort((a,b)=>(sort==="status"?rank[state(a.slug)]-rank[state(b.slug)]:0)||a.name.localeCompare(b.name));},[category,query,statusFilter,sort,connectionOverview.connections,connectionOverview.status]);
 const close=()=>{router.replace("/admin/integrations",{scroll:false});opener.current?.focus();};
 return <DashboardShell role="admin" title="Integrations" description="Connect supported business services to Octalve Cloud.">
 <DashboardPage eyebrow="Infrastructure" title="Integration Store"
  description="Connect and manage your hosting, domains, DNS, payments, business email, cloud and storage providers.">
  <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
   <p role="status" className="flex items-center gap-2 text-sm text-console-muted">{connectionOverview.status==="loading"&&<CloudLoader size={20}/>}{connectionOverview.status==="ready"
 ? connectionOverview.connections.filter(c=>c.state==="draft").length+" saved connections."
: connectionOverview.status==="unavailable"?"Saved connections are temporarily unavailable.":"Checking saved connections…"}</p>
   <div className="flex flex-wrap items-center gap-3">
    {connectionOverview.status==="unavailable"?<button type="button" onClick={connectionOverview.retry}
      className="min-h-10 rounded-xl border border-console-line px-3 py-2 text-xs font-medium text-console-primary hover:bg-blue-50">Retry connection status</button>:null}
    <Link href="/admin/servers" className="text-sm font-medium text-console-primary hover:underline">Manage hosting providers</Link>
   </div>
  </div>
  <section aria-label="Integration catalogue" className="overflow-hidden rounded-2xl border border-console-line bg-white">
   <div className="flex flex-col gap-3 border-b border-console-line p-4 md:flex-row md:items-center md:justify-between">
    <label className="relative block w-full max-w-lg"><span className="sr-only">Search integrations</span>
     <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-3.5 h-4 w-4 text-console-muted"/>
     <input type="search" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search integrations" autoComplete="off"
      className="min-h-11 w-full rounded-xl border border-console-line bg-slate-50 pl-10 pr-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-console-primary"/>
    </label><div className="flex flex-wrap items-center gap-2"><select aria-label="Connection status" value={statusFilter} onChange={e=>setStatusFilter(e.target.value as ConnectionStatus|"all")} className="min-h-11 rounded-lg border border-console-line bg-white px-3 text-sm"><option value="all">All statuses</option>{Object.entries(connectionStatusLabels).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select><select aria-label="Sort integrations" value={sort} onChange={e=>setSort(e.target.value as "status"|"name")} className="min-h-11 rounded-lg border border-console-line bg-white px-3 text-sm"><option value="status">Connected first</option><option value="name">Name A–Z</option></select></div><p aria-live="polite" className="text-xs font-medium text-console-muted">{visible.length} integrations</p>
   </div>
   <div aria-label="Integration categories" className="flex flex-wrap gap-2 border-b border-console-line p-4">
    {categories.map(c=><button key={c} type="button" onClick={()=>setCategory(c)} aria-pressed={category===c}
      className={"min-h-9 rounded-full px-3 py-2 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-console-primary "+(category===c?"bg-blue-50 text-console-primary":"bg-slate-100 text-slate-600 hover:bg-slate-200")}>{c}</button>)}
   </div>
   {visible.length?<ul onClickCapture={e=>{const target=e.target;if(target instanceof HTMLElement)opener.current=target.closest("a");}}
     className="grid min-w-0 gap-3 p-4 sm:grid-cols-2 xl:grid-cols-3">{visible.map(item=><ProviderCard key={item.slug} item={item} overviewStatus={connectionOverview.status} drafts={connectionOverview.connections.filter(c=>c.adapter_key===item.slug)}/>)}</ul>
    :<p role="status" className="p-10 text-center text-sm text-console-muted">No matches. Try another search or category.</p>}
  </section>
 </DashboardPage>
 {selected?<ProviderSideSheet key={selected.slug} item={selected} onClose={close} drafts={connectionOverview.connections.filter(c=>c.adapter_key===selected.slug)} draftSchemaAvailable={connectionOverview.supported.has(selected.slug)} overviewStatus={connectionOverview.status} onSaved={connectionOverview.retry}/>:null}
 </DashboardShell>;
}
