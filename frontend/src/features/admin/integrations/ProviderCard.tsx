import Link from "next/link";
import {ArrowRight} from "lucide-react";
import type {Integration} from "./catalog";
import {ProviderLogo} from "./ProviderLogo";
import type {DraftConnection} from "./connection-readback";
export type ConnectionStatus="connected"|"test"|"pending"|"revoked"|"disconnected"|"unknown";
export function providerStatus(drafts:readonly DraftConnection[],overviewStatus:"loading"|"ready"|"unavailable"):ConnectionStatus{
 if(overviewStatus!=="ready")return "unknown";
 if(drafts.some(c=>c.state==="draft"&&c.environment==="live"&&c.verification_status==="verified"))return "connected";
 if(drafts.some(c=>c.state==="draft"&&c.environment==="live"))return "pending";
 if(drafts.some(c=>c.state==="draft"&&c.environment==="test"))return "test";
 return drafts.some(c=>c.state==="revoked")?"revoked":"disconnected";
}
export const connectionStatusLabels:Record<ConnectionStatus,string>={connected:"Connected · verified",test:"Test account",pending:"Saved — verify access",revoked:"Revoked",disconnected:"Not connected",unknown:"Status unavailable"};
const statusStyle:Record<ConnectionStatus,string>={connected:"bg-emerald-50 text-emerald-700",test:"bg-orange-50 text-orange-800",pending:"bg-amber-50 text-amber-800",revoked:"bg-rose-50 text-rose-700",disconnected:"bg-rose-50 text-rose-700",unknown:"bg-slate-100 text-slate-600"};
export function ProviderCard({item,drafts,overviewStatus="ready"}:{item:Integration;drafts:readonly DraftConnection[];overviewStatus?:"loading"|"ready"|"unavailable"}){
 const status=providerStatus(drafts,overviewStatus);
 return <li><Link href={"/admin/integrations?provider="+encodeURIComponent(item.slug)} scroll={false} aria-label={"View "+item.name+" connection details"}
 className="group flex h-full min-h-52 min-w-0 flex-col gap-3 rounded-2xl border border-console-line bg-white p-4 hover:border-blue-300 hover:bg-blue-50/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-console-primary">
 <div className="flex items-start justify-between gap-2"><ProviderLogo item={item}/>
  <span className={"inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] "+statusStyle[status]}><span aria-hidden="true" className="size-1.5 rounded-full bg-current"/>{overviewStatus==="loading"?"Checking status":status==="pending"&&drafts.some(c=>c.state==="draft"&&c.environment==="live"&&c.verification_status==="recheck_required")?"Recheck access":connectionStatusLabels[status]}</span></div>
 <div><h3 className="text-sm font-medium text-console-ink">{item.name}</h3>
  <p className="mt-2 text-xs leading-5 text-console-muted">{item.summary}</p></div>
 <span className="mt-auto inline-flex items-center gap-2 text-xs font-medium text-console-primary">View connection<ArrowRight aria-hidden="true" className="h-4 w-4"/></span>
 </Link></li>;
}
