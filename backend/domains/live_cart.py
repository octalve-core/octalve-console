"""Live mixed registrar/shared-hosting basket, one invoice and durable per-line claims."""
from decimal import Decimal
from uuid import UUID
from providers.registrar_execution import ADAPTERS as ASYNC_REGISTRARS
from django.core import signing
from .checkout_quotes import encode_quote, decode_quote
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction,DatabaseError
from rest_framework.decorators import api_view,permission_classes,throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from billing.models import Invoice
from billing.contact import billing_contact_snapshot
from orders.models import Order,OrderItem
from orders.serializers import require_hosting_domains
from orders.shopping_cart import MAX_CHECKOUT_DOMAINS
from providers.registrar_live_policy import load
from providers.connection_vault import VaultUnavailable
from providers.connection_models import IntegrationConnection,IntegrationCredentialVersion
from providers.cloudflare_int01 import CloudflareINT01Denied
from providers.resellerclub_live import ResellerClubUnavailable
from providers.registrar_names import require_standard_domain as require_domain
from .models import Domain,TLDPricing
from .live_registration import KEY,SALT,HEADERS,quote,validate_contact,account_id,digest,enabled,RegistrationRefused,valid_years,retail_for,selected_nameservers
from .combined_cart import services_for
from .pilot import DomainPurchaseThrottle

CART="live_domain_cart_v1"
CART_SALT="octalve.live-domain-cart.v1"

def service_snapshot(items):
    result=[]
    for item in items:
        p=item["plan"];cycle=item["billing_cycle"];offer=item.get("published_catalog_offer")
        if item["item_type"]!="hosting" or item["quantity"]!=1 or not offer:
            raise RegistrationRefused("Only published shared/WordPress hosting is supported with live domains.")
        snap={"revision":offer.revision,"plan_id":p.pk,"currency":p.currency,
            "supplier_provider_id":offer.snapshot["supplier_provider_id"],"technical_package_id":offer.snapshot["technical_package_id"],
            "price":str(cycle.price),"setup_fee":str(cycle.setup_fee),"billing_period":cycle.cycle_key}
        result.append({"product_id":p.product_id,"plan_id":p.pk,"billing_cycle_id":cycle.pk,"item_type":"hosting",
            "description":item["description"],"domain_name":item["domain_name"],"quantity":1,
            "unit_price":str(item["unit_price"]),"cycle_key":cycle.cycle_key,"months":cycle.months,"config":{"catalog_offer_snapshot":snap}})
    return result

def validate_selection(names,services):
    # Legacy string selections retain the one-year default. A structured
    # selection carries the customer's term through the signed basket.
    if (not isinstance(names,list) or not 1<=len(names)<=MAX_CHECKOUT_DOMAINS
        or not isinstance(services,list) or len(names)+len(services)>20):
        raise RegistrationRefused()
    selections={}
    for item in names:
        if isinstance(item,str):
            name,years,ns=item,1,None
        elif isinstance(item,dict) and {"domain","years"}<=set(item)<={"domain","years","nameservers"}:
            name,years,ns=item["domain"],item["years"],item.get("nameservers")
        else:
            raise RegistrationRefused()
        if not valid_years(years):
            raise RegistrationRefused()
        name=require_domain(name)
        if name in selections:
            raise RegistrationRefused()
        selections[name]=(years,ns)
    names=[(name,*selection) for name,selection in sorted(selections.items())]
    if any(not isinstance(i,dict) or set(i)!={"plan_id","offer_revision","cycle_key","domain_name","quantity"} for i in services):
        raise RegistrationRefused()
    return names

def quote_cart(user,names,services):
    names=validate_selection(names,services)
    grants=[decode_quote(quote(user,name,years=years,**({"nameservers":ns} if ns is not None else {}))["quote"],salt=SALT) for name,years,ns in names]
    with transaction.atomic():
        items=services_for(services);require_hosting_domains(items);snaps=service_snapshot(items)
    lines=[{"name":g["domain"],"amount":g["retail"],"kind":"domain","period":f"{g['years']} year"+("s" if g["years"]!=1 else "")} for g in grants]+[
        {"name":s["description"],"amount":s["unit_price"],"kind":"hosting","domain":s["domain_name"],"period":s["cycle_key"]} for s in snaps]
    total=sum(Decimal(x["amount"]) for x in lines)
    if total<=0 or total>Decimal("9999999999.99"):raise RegistrationRefused()
    return {"quote":encode_quote({"owner":user.pk,"domains":grants,"services":services,"snapshots":snaps,"total":str(total)},salt=CART_SALT),
        "lines":lines,"total":str(total),"currency":"NGN",
        "privacy_domains":[g["domain"] for g in grants if g.get("privacy_required")]}

@transaction.atomic
def accept_cart(user,token,contact,checkout_id,*,privacy=False):
    if not enabled() or user.role!="client" or not user.is_active or not user.email_verified_at: raise RegistrationRefused()
    if not isinstance(token,str) or len(token)>65536: raise RegistrationRefused()
    basket=decode_quote(token,salt=CART_SALT)
    if basket["owner"]!=user.pk:raise RegistrationRefused()
    key=str(UUID(checkout_id))
    contact=validate_contact(user,contact)
    type(user).objects.select_for_update().get(pk=user.pk)
    prior=Order.objects.filter(client=user,metadata__live_domain_cart_v1__checkout_id=key).first()
    if prior:
        if prior.metadata[CART]["basket_digest"]!=digest(basket) or prior.metadata[CART]["contact_digest"]!=digest(contact):raise RegistrationRefused()
        inv=prior.invoices.get()
        return {"invoice_public_id":str(inv.public_id)}
    selections=validate_selection([{"domain":g["domain"],"years":g["years"],**({"nameservers":g["nameservers"]} if "nameservers" in g else {})} for g in basket["domains"]],basket["services"])
    names=[name for name,_,_ in selections]
    rates={p.tld:p for p in TLDPricing.objects.select_for_update().filter(tld__in=sorted({'.'+n.rsplit('.',1)[1] for n in names}),status="active").order_by("tld")}
    rows=[]
    for g in basket["domains"]:
        p=rates["."+g["domain"].rsplit(".",1)[1]]
        if g["owner"]!=user.pk or g["operation"]!="register" or not valid_years(g["years"]) or str(retail_for(p,"register",g["years"]))!=g["retail"] or p.metadata.get("published_registrar")!=g["route"] or p.metadata.get("published_registrar_cost_v1")!=g["cost"]:raise RegistrationRefused()
        row,_=load(g["route"])
        require_domain(g["domain"],row.adapter_key)
        if row.adapter_key == "spaceship" and (privacy is not True or g.get("privacy_required") is not True):
            raise RegistrationRefused("Confirm domain privacy before ordering.")
        if row.adapter_key in ASYNC_REGISTRARS:
            from providers.registrar_execution import validate_request
            validate_request(row.adapter_key,contact)
        if row.adapter_key=="namecheap":
            from providers.namecheap_live import validate_contact as validate_namecheap_contact
            validate_namecheap_contact(contact)
        if g["years"]!=1 and row.adapter_key not in ("cloudflare-registrar-live","namecheap"):raise RegistrationRefused()
        if p.is_premium or p.local_presence_required or p.requires_id_protection or p.requires_dnssec: raise RegistrationRefused()
        if "nameservers" in g:selected_nameservers(row,g["nameservers"])
        rows.append((g,p,row))
    if Domain.objects.filter(domain_name__in=names).exists():raise RegistrationRefused("Resume the existing domain invoice.")
    items=services_for(basket["services"]);require_hosting_domains(items);snaps=service_snapshot(items)
    if snaps!=basket["snapshots"]:raise RegistrationRefused()
    order=Order.objects.create(client=user,status="pending_payment",currency="NGN",metadata={"billing_contact":billing_contact_snapshot(user)})
    claims=[]
    for g,p,row in rows:
        item=OrderItem.objects.create(order=order,item_type="domain",product_id=0,plan_id=0,billing_cycle_id=0,domain_name=g["domain"],description=g["domain"]+f" registration ({g['years']} year"+("s)" if g["years"]!=1 else ")"),unit_price=Decimal(g["retail"]),cycle_key=f"{g['years']}yr",months=12*g["years"])
        claim=Domain.objects.create(client=user,domain_name=g["domain"],tld=p.tld,order_item=item,registration_type="register",registrar=row.adapter_key,status="pending",is_active=False,registration_date=None,auto_renew=False,registrant_contact=contact,metadata={KEY:{"state":"queued","grant":signing.dumps({**g,**({"privacy_consent": True} if row.adapter_key=="spaceship" else {}),"order":order.pk,"item":item.pk,"account_id":account_id(row),"contact_digest":digest(contact)},salt=SALT)}})
        claims.append({"domain_id":claim.pk,"item":item.pk})
    for s in snaps:
        OrderItem.objects.create(order=order,**{**s,"unit_price":Decimal(s["unit_price"])})
    order.refresh_from_db()
    if order.total!=Decimal(basket["total"]):raise RegistrationRefused()
    order.metadata={**order.metadata,KEY:{"claims":claims},CART:{"checkout_id":key,"basket_digest":digest(basket),"contact_digest":digest(contact),
        "contract":signing.dumps({"order":order.pk,"owner":user.pk,"claims":claims,"total":basket["total"],"items":item_snapshot(order)},salt=CART_SALT)}}
    order.save(update_fields=["metadata","updated_at"])
    invoice=Invoice.create_from_order(order)
    return {"invoice_public_id":str(invoice.public_id)}

def item_snapshot(order):
    return [{"id":i.pk,"kind":i.item_type,"domain":i.domain_name,"amount":str(i.subtotal),"plan":i.plan_id,
        "quantity":i.quantity,"months":i.months,"config":i.config} for i in order.items.order_by("pk")]

def claims_for(order):
    if CART not in order.metadata:
        if order.items.count()!=1:raise RegistrationRefused()
        return [order.metadata[KEY]]
    contract=signing.loads(order.metadata[CART]["contract"],salt=CART_SALT)
    claims=order.metadata[KEY]["claims"]
    if (contract["owner"]!=order.client_id or contract["order"]!=order.pk or contract["claims"]!=claims
        or Decimal(contract["total"])!=order.total or contract["items"]!=item_snapshot(order)
        or not 1<=len(claims)<=MAX_CHECKOUT_DOMAINS
        or {c["item"] for c in claims}!=set(order.items.filter(item_type="domain").values_list("pk",flat=True))):
        raise RegistrationRefused()
    return claims

def payment_ready(invoice):
    order=invoice.order
    for c in claims_for(order):
        d=Domain.objects.select_for_update().get(pk=c["domain_id"],client_id=invoice.client_id,order_item_id=c["item"],order_item__order_id=order.pk,status="pending")
        grant=signing.loads(d.metadata[KEY]["grant"],salt=SALT)
        if (d.metadata[KEY]["state"]!="queued" or grant["order"]!=order.pk or grant["owner"]!=invoice.client_id
            or grant["item"]!=d.order_item_id or grant["domain"]!=d.domain_name or digest(d.registrant_contact)!=grant["contact_digest"]
            or Decimal(grant["retail"])!=d.order_item.subtotal or not valid_years(grant["years"]) or d.order_item.months!=12*grant["years"] or grant.get("currency")!="NGN" or order.currency!="NGN"):
            raise RegistrationRefused()
        row,_=load(grant["route"])
        if row.adapter_key!=d.registrar or account_id(row)!=grant["account_id"] or d.registration_type!=grant.get("operation","register"):
            raise RegistrationRefused()
        if d.registration_type=="transfer":
            from .transfer_secret import open_code
            open_code(d)
    return True

def all_domains_confirmed(order):
    if KEY not in order.metadata: return True
    for c in claims_for(order):
        if not Domain.objects.filter(pk=c["domain_id"],order_item_id=c["item"],client_id=order.client_id,
            metadata__live_domain_registration_v1__state="confirmed",provider_domain_id__isnull=False).exists():
            return False
    return True

def finish_domain_order(order):
    if not all_domains_confirmed(order): return
    if not order.items.exclude(item_type="domain").exists():
        order.mark_provisioned()
    else:
        from services.commercial_scheduler import wake
        wake("staging")

@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([DomainPurchaseThrottle])
def checkout(request):
    try:
        data=request.data
        if not isinstance(data,dict):raise RegistrationRefused()
        if set(data)=={"domains","services"}:
            return Response(quote_cart(request.user,data["domains"],data["services"]),headers=HEADERS)
        if set(data)-{"privacy"}=={"quote","contact","checkout_id","consent"} and data["consent"] is True:
            return Response(accept_cart(request.user,data["quote"],data["contact"],data["checkout_id"],privacy=data.get("privacy")),status=201,headers=HEADERS)
        raise RegistrationRefused()
    except (RegistrationRefused,ResellerClubUnavailable,CloudflareINT01Denied,VaultUnavailable,DjangoValidationError,DatabaseError,KeyError,TypeError,ValueError,ArithmeticError,signing.BadSignature,IntegrationConnection.DoesNotExist,IntegrationCredentialVersion.DoesNotExist,TLDPricing.DoesNotExist):
        raise ValidationError("Live cart is unavailable or changed. No new payment was initiated.") from None

