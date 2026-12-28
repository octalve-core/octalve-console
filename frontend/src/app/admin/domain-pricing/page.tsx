import {DashboardShell} from "@/components/layout/DashboardShell";
import {DomainRateCardSettings} from "@/features/admin/settings/components/DomainRateCardSettings";
export default function DomainPricingPage(){
 return <DashboardShell role="admin" title="Domain pricing" description="Manage supplier costs and retail domain prices."><DomainRateCardSettings/></DashboardShell>;
}
