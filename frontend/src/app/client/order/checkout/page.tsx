import { ServiceCheckout } from "@/features/client/checkout/ServiceCheckout";
import { DomainCheckout } from "@/features/client/checkout/DomainCheckout";
import { ServiceCartCheckout } from "@/features/client/checkout/ServiceCartCheckout";
import { CombinedCartCheckout } from "@/features/client/checkout/CombinedCartCheckout";
import { CartView } from "@/features/client/checkout/CartView";
import { redirect } from "next/navigation";
import {ClientProcessingView} from "@/features/client/views/ClientProcessingView";

export default async function ClientCheckoutPage({searchParams}: {
  searchParams: Promise<{domain?: string; product?: string; plan?: string; cycle?: string; category?: string; revision?: string; existing?: string; view?: string; invoice?: string}>;
}) {
  const {domain, product, plan, cycle, category, revision, existing, view, invoice} = await searchParams;
  if (view === "invoice") {
    if (typeof invoice !== "string" || !/^(?:[1-9][0-9]{0,14}|[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})$/.test(invoice)) redirect("/client/invoices");
    return <ClientProcessingView key={invoice}/>;
  }
  if (view === "combined-review") {
    if (invoice !== undefined && (typeof invoice !== "string" || !/^(?:[1-9][0-9]{0,14}|[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})$/.test(invoice))) redirect("/client/order/checkout?view=cart");
    return <CombinedCartCheckout invoice={invoice ? Number(invoice) : undefined}/>;
  }
  if (view === "cart") return <CartView/>;
  if (view === "service-review") return <ServiceCartCheckout/>;
  if (product === "domain") {
    if (existing === "1" && domain === undefined) redirect("/client/invoices");
    if (typeof domain !== "string" || !/^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/i.test(domain)) {
      redirect("/client/domains/register");
    }
    return <DomainCheckout domain={domain.toLowerCase()}/>;
  }
  if (!plan || !cycle) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries({plan, cycle, category, revision})) {
      if (typeof value === "string" && value) query.set(key, value);
    }
    redirect(query.size ? `/client/order?${query}` : "/client/order");
  }
  return <ServiceCheckout />;
}
