"use client";
import {useState} from "react";
import {AdminResourceDirectory} from "../components/AdminResourceDirectory";
import Link from "next/link";
import {AdminDNSClaimQueue} from "../components/AdminDNSClaimQueue";
import {AdminCustomerDirectoryView} from "./AdminCustomerDirectoryView";
import {DashboardPage} from "@/components/layout/DashboardPage";
import {DashboardShell} from "@/components/layout/DashboardShell";
import {DirectoryLoadingSkeleton} from "@/components/design-system/DirectoryLoadingSkeleton";
import {ErrorState} from "@/components/feedback/ErrorState";
import {useAutoSync} from "@/lib/hooks/useAutoSync";
import {adminResourceConfig,type AdminResourceKey} from "../data/admin-resource-config";
import {normalizeAdminRecord,unwrapAdminList} from "../utils/admin-record-normalizer";
import type {AdminRecord} from "../data/admin-demo-data";
const normalizeRecord=normalizeAdminRecord;
export function AdminResourceListView({resource}:{resource:AdminResourceKey}){
 if(resource==="customers")return <AdminCustomerDirectoryView/>;
 return <OtherAdminResourceListView resource={resource}/>;
}
function OtherAdminResourceListView({resource}:{resource:Exclude<AdminResourceKey,"customers">}){
 const config=adminResourceConfig[resource];
 const [records,setRecords]=useState<AdminRecord[]>([]);
 const [isLoading,setIsLoading]=useState(true);
 const [error,setError]=useState("");
 async function loadRecords(quiet=false){
  if(!quiet)setIsLoading(true);
  try{
   const response=await config.loader();
   const apiRecords=unwrapAdminList(response).map(item=>normalizeRecord(item, config.key));
   setRecords(apiRecords);setError("");
  }catch{
   if(!quiet)setRecords([]);
   setError("We couldn’t load your records. Please try again.");
  }finally{setIsLoading(false);}
 }
 useAutoSync(loadRecords,resource);
 return <DashboardShell role="admin" title={config.title} description={config.description}>
  <DashboardPage eyebrow={config.eyebrow} title={config.title} description={config.description}>
   <div className="space-y-4">
    {resource==="domains"?<div className="flex flex-wrap justify-end gap-2"><Link className="rounded-lg border border-console-line bg-white px-4 py-2 text-sm font-medium" href="/admin/integrations?category=Domains">Registrar connections</Link><Link className="rounded-lg border border-console-line bg-white px-4 py-2 text-sm font-medium" href="/admin/domain-pricing">TLD pricing</Link></div>:null}
    {error?<ErrorState description={error}/>:null}
    {isLoading?<DirectoryLoadingSkeleton label={config.title}/>:
     !error||records.length?<AdminResourceDirectory resource={resource} records={records}
      emptyTitle={config.emptyTitle} emptyDescription={config.emptyDescription}
      detailEnabled={resource!=="provisioning"}
      create={config.createHref?{href:config.createHref,label:config.createLabel??"Create"}:undefined}/>:null}
    {resource==="domains"?<details className="rounded-xl border border-console-line bg-white p-4"><summary className="cursor-pointer text-sm font-medium">External DNS verification</summary><div className="mt-4"><AdminDNSClaimQueue/></div></details>:null}
   </div>
  </DashboardPage>
 </DashboardShell>;
}
