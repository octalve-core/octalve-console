"use client";

import {useMemo} from "react";
import {useRouter} from "next/navigation";
import {Globe2,Server} from "lucide-react";
import {ServiceUsageRing} from "./ServiceUsageRing";
import {serviceDate} from "../utils/service-contract";
import {CloudRecordDirectory,type CloudRecord} from "@/components/data/CloudRecordDirectory";
import type {ClientRecord} from "../data/client-record-types";

export type ClientEssentialResource="services"|"domains";

export function essentialRecords(resource:ClientEssentialResource,records:readonly ClientRecord[]):CloudRecord[]{
  return records.map(record=>({
    id:record.id,
    title:record.title,
    subtitle:record.subtitle,
    reference:record.meta==="—"?"":record.meta,
    amount:record.amount,
    date:resource==="services"?serviceDate(record.service?.nextDueDate||null):record.date,
    dateLabel:resource==="services"?"Next due":"Expires",
    href:record.actionHref,
    category:resource==="services"?record.service?.serviceType:undefined,
    extra:resource==="services"&&record.service?.usage?
      <ServiceUsageRing label="Disk" used={record.service.usage.diskUsedMb}
        limit={record.service.usage.diskLimitMb} compact/>:undefined,
    status:record.status,
    icon:resource==="domains"?<Globe2 className="h-5 w-5" aria-hidden="true"/>:
      <Server className="h-5 w-5" aria-hidden="true"/>,
    details:{Package:record.service?.planName||record.subtitle,
      Domain:record.service?.domain||record.title,Reference:record.meta},
  }));
}

/** One canonical desktop table / mobile card / action sheet, fed by verified API records. */
export function ClientEssentialRecords({resource,records,emptyTitle,emptyDescription}:{
  resource:ClientEssentialResource;records:readonly ClientRecord[];
  emptyTitle:string;emptyDescription:string;
}){
  const router=useRouter();
  const rows=useMemo(()=>essentialRecords(resource,records),[records,resource]);

  function openDetails(row:CloudRecord){
    const verified=records.find(item=>item.id===row.id);
    if(verified?.actionHref)router.push(verified.actionHref);
  }

  return <CloudRecordDirectory
    label={resource==="domains"?"Domains":"Services"}
    records={rows}
    onOpen={openDetails}
    actions={resource==="domains"?[
      {label:"Manage domain",onSelect:openDetails},
      {label:"DNS records",onSelect:row=>router.push(
        `/client/domains/${encodeURIComponent(row.id)}/dns`)},
      {label:"Nameservers",onSelect:row=>router.push(
        `/client/domains/${encodeURIComponent(row.id)}/nameservers`)},
      {label:"Renewal options",onSelect:row=>router.push(
        `/client/domains/${encodeURIComponent(row.id)}/renewal`)},
    ]:resource==="services"?[
      {label:"Manage service",onSelect:openDetails},
      {label:"View usage",onSelect:row=>router.push(
        `/client/services/${encodeURIComponent(row.id)}#usage`)},
      {label:"Renewal options",onSelect:row=>router.push(
        `/client/services/${encodeURIComponent(row.id)}#renewal`)},
      {label:"Check hosting readiness",available:row=>row.category==="hosting",
        onSelect:row=>router.push(
          `/client/services/${encodeURIComponent(row.id)}/hosting-status`)},
    ]:[]}
    emptyMessage={records.length===0?emptyTitle+" — "+emptyDescription:"No matching records. Try another filter."}
    columns={[
      {key:"name",label:resource==="domains"?"Domain name":"Service",
        render:row=><span className="block min-w-0 truncate font-medium text-console-ink">{row.title}</span>},
      {key:"package",label:resource==="domains"?"Registration":"Plan",
        render:row=><span className="text-console-muted">
          {records.find(item=>item.id===row.id)?.service?.planName||row.subtitle||"—"}
        </span>},
      {key:"due",label:resource==="domains"?"Expires":"Next due",
        render:row=><span className="text-console-muted">{row.date||"—"}</span>},
      ...(resource==="services"?[{
        key:"usage",label:"Disk usage",
        render:(row:CloudRecord)=>{
          const usage=records.find(item=>item.id===row.id)?.service?.usage;
          return usage?<ServiceUsageRing label="Disk" used={usage.diskUsedMb}
            limit={usage.diskLimitMb} compact/>:
            <span className="text-xs text-console-muted">Unavailable</span>;
        },
      }]:[]),
    ]}
  />;
}
