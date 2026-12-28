import {DashboardShell} from "@/components/layout/DashboardShell";
import {DomainRateCardSettings} from "@/features/admin/settings/components/DomainRateCardSettings";
export default async function DomainPricingPage({searchParams}:{searchParams:Promise<{edit?:string|string[]}>}){
 const query=await searchParams;
 const edit=typeof query.edit==="string"?query.edit:undefined;
 return <DashboardShell role="admin" title={edit?"Edit domain pricing":"Domain pricing"} description="Manage supplier costs and retail domain prices."><DomainRateCardSettings key={edit??"directory"} editTld={edit}/></DashboardShell>;
}
