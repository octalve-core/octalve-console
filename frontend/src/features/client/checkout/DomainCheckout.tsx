"use client";
import {CloudLoader} from "@/components/shared-commerce/CloudLoader";
import {useEffect,useState} from "react";
import Link from "next/link";
import {DashboardShell} from "@/components/layout/DashboardShell";
import type {NameserverOptions} from "./NameserverChoice";
import {LiveDomainRegistration,liveRegistrationReadiness} from "./LiveDomainRegistration";

export function DomainCheckout({domain}:{domain:string}){
 const [mode,setMode]=useState<"checking"|"live"|"unavailable">("checking");
 const [terms,setTerms]=useState<number[]>([1]);
 const [nameservers,setNameservers]=useState<NameserverOptions>();
 const [existing,setExisting]=useState<string>();
 useEffect(()=>{
  let current=true;
  setMode("checking");setExisting(undefined);
  void liveRegistrationReadiness(domain).then(result=>{if(current){setExisting(result.invoice_public_id);setTerms(result.registration_terms??[1]);setNameservers(result.nameserver_options);setMode(result.available?"live":"unavailable");}}).catch(()=>{if(current)setMode("unavailable");});
  return()=>{current=false;};
 },[domain]);
 return <DashboardShell role="client" title="Checkout" description="Review your domain order.">
  {mode==="checking"?<p role="status" className="flex items-center gap-2"><CloudLoader size={20}/>Checking registration options…</p>:mode==="live"?<LiveDomainRegistration key={domain} domain={domain} existingInvoice={existing} registrationTerms={terms} nameserverOptions={nameservers}/>:<div className="space-y-3 rounded-xl border p-5"><p role="alert">Registration is currently unavailable for this domain. No order or payment has been created.</p><Link href="/client/domains/register" className="text-console-primary underline">Search another domain</Link></div>}
 </DashboardShell>;
}
