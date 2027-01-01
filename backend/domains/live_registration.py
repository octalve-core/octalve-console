"""One-year Cloudflare live registration: quote, customer claim, paid fulfillment.

Uses the existing checkout and independently verified ledger. A durable
uncertainty fence precedes the supplier request. No blind resubmission.
"""
from decimal import Decimal,InvalidOperation
from datetime import timedelta
import re
import hashlib
import hmac
import json
from uuid import UUID
from providers.registrar_execution import ADAPTERS as ASYNC_REGISTRARS
from django.conf import settings
from django.core import signing
from .checkout_quotes import encode_quote, decode_quote
from django.db import transaction,DatabaseError
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.core.validators import validate_email
from django.core.exceptions import ValidationError as DjangoValidationError
from dateutil.relativedelta import relativedelta
from rest_framework.decorators import api_view,permission_classes,throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError,NotFound
from rest_framework.response import Response
from audit.models import AuditLog
from billing.models import Invoice
from billing.contact import billing_contact_snapshot
from orders.models import Order,OrderItem
from payments.models import PaymentGateway,Transaction
from payments.live_binding import resolve_live_key
from provisioning.authority import require_verified_settlement,SettlementNotVerified
from providers.registrar_live_policy import ready,load,policy
from providers.resellerclub_live import ResellerClub,ResellerClubUnavailable
from providers.registrar_live_transport import request as registrar_request
from providers.cloudflare_int01 import CloudflareINT01,FixedCloudflareTransport,CloudflareINT01Denied
from providers.registrar_names import require_standard_domain as require_domain
from providers.namecheap_live import Namecheap, validate_contact as validate_namecheap_contact
from providers.connection_models import IntegrationConnection,IntegrationCredentialVersion
from providers.connection_vault import VaultUnavailable
from .models import Domain,TLDPricing
from .pilot import DomainPurchaseThrottle

KEY="live_domain_registration_v1"
SALT="octalve.live-domain-registration.v1"
HEADERS={"Cache-Control":"private, no-store"}
class RegistrationRefused(ValueError):
    pass

def enabled():
    from payments.live_reconciliation import enabled as payment_enabled
    return bool(ready() and payment_enabled() and settings.CLOUD_HOSTED_CHECKOUT_ENABLED
                and settings.CLOUD_HOSTED_CHECKOUT_HTTP_ENABLED)

def connector(route):
    row,secret=load(route)
    if row.adapter_key in ASYNC_REGISTRARS:
        from providers.registrar_execution import adapter
        return row,secret,adapter(row,secret)
    if row.adapter_key=="resellerclub":
        return row,secret,ResellerClub(row.public_settings["reseller_id"],secret,"live")
    if row.adapter_key=="namecheap":
        return row,secret,Namecheap(row.public_settings,secret)
    return row,secret,CloudflareINT01(row.public_settings["account_id"],FixedCloudflareTransport(secret))

def account_id(row):
    if row.adapter_key in ASYNC_REGISTRARS:
        return row.public_settings.get("reseller_username",str(row.pk))
    return row.public_settings[{"resellerclub":"reseller_id","namecheap":"api_username"}.get(row.adapter_key,"account_id")]

def cost_snapshot(price,domain,years=1):
    route=price.metadata.get("published_registrar")
    cost=price.metadata.get("published_registrar_cost_v1")
    if (price.status!="active" or not isinstance(route,dict) or not isinstance(cost,dict)
        or route.get("revision")!=cost.get("revision") or price.register_price<=0):
        raise RegistrationRefused("Republish verified registrar pricing.")
    row,secret,adapter=connector(route)
    require_domain(domain,row.adapter_key)
    if price.is_premium or price.local_presence_required or price.requires_id_protection or price.requires_dnssec:
        raise RegistrationRefused("Registry-specific requirements are not qualified.")
    proof=adapter.live_domain_check(domain)
    if (proof.get("name")!=domain or proof.get("registrable") is not True or proof.get("currency")!=cost["currency"]
        or Decimal(proof["registration_cost"])>Decimal(cost["registration_cost"])
        or Decimal(proof["registration_cost"])*Decimal(cost["ngn_per_unit"])>price.register_price):
        raise RegistrationRefused("Availability or supplier price changed.")
    if years != 1:
        if row.adapter_key == "namecheap":
            # An explicitly published, exact supplier duration is mandatory.
            term = str(years)
            if (term not in proof.get("registration_term_costs", {}) or
                    term not in cost.get("registration_term_costs", {}) or
                    Decimal(proof["registration_term_costs"][term]) > Decimal(cost["registration_term_costs"][term])):
                raise RegistrationRefused("Supplier term cost changed or is not published.")
        elif row.adapter_key!="cloudflare-registrar-live" or years not in adapter.supported_registration_terms(price.tld[1:],live=True):
            raise RegistrationRefused("Supplier does not support this term.")
        if Decimal(proof["renewal_cost"])>Decimal(cost["renewal_cost"]):
            raise RegistrationRefused("Supplier renewal price changed.")
        if supplier_total(proof,years)*Decimal(cost["ngn_per_unit"])>retail_for(price,"register",years):
            raise RegistrationRefused("Supplier price changed.")
    if row.adapter_key in ASYNC_REGISTRARS and not adapter.purchase_allowed(proof["currency"],supplier_total(proof,years)):
        raise RegistrationRefused("Supplier funding unavailable.")
    if row.adapter_key=="namecheap" and adapter.balance(proof["currency"])<supplier_total(proof,years):
        raise RegistrationRefused("Supplier balance insufficient.")
    return route,cost,proof,row

def valid_years(years):
    return type(years) is int and years in (1,2,3,5,10)

def supplier_total(proof,years):
    if years>1 and str(years) in proof.get("registration_term_costs", {}):
        return Decimal(proof["registration_term_costs"][str(years)])
    return Decimal(proof["registration_cost"])+(Decimal(proof["renewal_cost"])*(years-1) if years>1 else Decimal(0))

def retail_for(price,operation,years):
    if not valid_years(years) or (operation=="transfer" and years!=1):
        raise RegistrationRefused("Unsupported registration term.")
    if operation=="transfer":
        return price.transfer_price
    if years==1:
        return price.register_price
    from .tld_pricing_admin import published_registration_terms
    value=published_registration_terms(price).get(str(years))
    if not value:
        raise RegistrationRefused("This registration term is not published.")
    return Decimal(value)

def nameserver_options(row):
    """Only advertise delegation choices that the approved supplier can execute."""
    config=policy(row) if row.adapter_key in ("resellerclub","namecheap",*ASYNC_REGISTRARS) else None
    return {"custom":bool(config),"default":config["nameservers"] if config else []}

def selected_nameservers(row,requested=None):
    from providers.resellerclub_live import nameservers
    options=nameserver_options(row)
    if requested is None:
        return options["default"] if options["custom"] else None
    if not options["custom"]:
        raise RegistrationRefused("Custom nameservers are not supported by this registrar.")
    return nameservers(requested)

def quote(user,name,operation="register",years=1,nameservers=None):
    if not enabled() or user.role!="client" or not user.is_active or not user.email_verified_at:
        raise RegistrationRefused("Verified customer and live checkout required.")
    if not valid_years(years) or (operation=="transfer" and years!=1):
        raise RegistrationRefused("Unsupported registration term.")
    name=require_domain(name)
    if name.count(".")!=1:
        raise RegistrationRefused("Only reviewed standard generic domain extensions are supported.")
    gateway=next((g for g in PaymentGateway.objects.filter(code__in=("paystack","flutterwave","monnify"),status="active",test_mode=False) if resolve_live_key(g)),None)
    if not gateway or not resolve_live_key(gateway):
        raise RegistrationRefused("Live payment gateway unavailable.")
    if Domain.objects.filter(domain_name__iexact=name).exists():
        raise RegistrationRefused("Domain already has a claim.")
    price=TLDPricing.objects.get(tld="."+name.rsplit(".",1)[1],status="active")
    if operation=="transfer":
        if price.is_premium or price.local_presence_required or price.requires_id_protection or price.requires_dnssec:
            raise RegistrationRefused()
        route=price.metadata.get("published_registrar");cost=price.metadata.get("published_registrar_cost_v1")
        row,_,adapter=connector(route)
        if row.adapter_key not in ("resellerclub","namecheap",*ASYNC_REGISTRARS) or route.get("revision")!=cost.get("revision"):
            raise RegistrationRefused()
        proof=adapter.standard_transfer(name)
        supplier=Decimal(proof["transfer_cost"])
        if row.adapter_key in ASYNC_REGISTRARS and not adapter.purchase_allowed(proof["currency"],supplier):
            raise RegistrationRefused("Supplier funding unavailable.")
        if (proof.get("name")!=name or proof.get("registrable") is not True or
                (row.adapter_key=="namecheap" and adapter.balance(proof["currency"])<supplier)):
            raise RegistrationRefused()
        if proof["currency"]!=cost["currency"] or supplier<=0 or supplier>Decimal(cost["transfer_cost"]) or supplier*Decimal(cost["ngn_per_unit"])>price.transfer_price:
            raise RegistrationRefused()
        retail=price.transfer_price
    elif operation=="register":
        retail=retail_for(price,operation,years)
        route,cost,proof,row=cost_snapshot(price,name,years)
    else: raise RegistrationRefused()
    delegation=selected_nameservers(row,nameservers)
    grant={"owner":user.pk,"domain":name,"route":route,"cost":cost,"retail":str(retail),"operation":operation,
        "supplier_amount":proof["transfer_cost"] if operation=="transfer" else str(supplier_total(proof,years)),"currency":"NGN","years":years}
    if delegation is not None:grant["nameservers"]=delegation
    if row.adapter_key == "spaceship":
        grant["privacy_required"] = True
    return {"quote":encode_quote(grant,salt=SALT),"domain":name,"amount":grant["retail"],"currency":"NGN","years":years,"nameservers":delegation,
            **({"privacy_required":True} if grant.get("privacy_required") else {})}

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def validate_contact(user,data):
    if not isinstance(data,dict) or set(data)!={"name","phone","street","city","state","country_code","postal_code"}:
        raise RegistrationRefused("Complete registrant contact is required.")
    if any(not isinstance(x,str) or x!=x.strip() or not 1<=len(x)<=200 or any(ord(c)<32 for c in x) for x in data.values()):
        raise RegistrationRefused("Invalid contact details.")
    if not re.fullmatch(r"\+[1-9][0-9]{0,2}\.[0-9]{4,14}",data["phone"]) or not re.fullmatch(r"[A-Z]{2}",data["country_code"]):
        raise RegistrationRefused("Use international phone and country code.")
    validate_email(user.email)
    return {"email":user.email,"phone":data["phone"],"postal_info":{"name":data["name"],
        "address":{k:data[k] for k in ("street","city","state","country_code","postal_code")}}}

@transaction.atomic
def accept(user,token,contact,auth_code=None,*,privacy=False):
    if not enabled() or user.role!="client" or not user.is_active or not user.email_verified_at:
        raise RegistrationRefused("Verified customer and live checkout required.")
    if not isinstance(token,str) or len(token)>16384:
        raise RegistrationRefused("Invalid quote.")
    grant=decode_quote(token,salt=SALT)
    name=require_domain(grant["domain"])
    if grant["owner"]!=user.pk or not valid_years(grant["years"]) or grant.get("currency")!="NGN":
        raise RegistrationRefused("Quote ownership mismatch.")
    contact=validate_contact(user,contact)
    operation=grant.get("operation","register")
    if operation=="transfer":
        from providers.resellerclub_live import secret_code
        secret_code(auth_code)
    elif operation!="register" or auth_code is not None:
        raise RegistrationRefused()
    price=TLDPricing.objects.select_for_update().get(tld="."+name.rsplit(".",1)[1],status="active")
    if (price.metadata.get("published_registrar")!=grant["route"] or price.metadata.get("published_registrar_cost_v1")!=grant["cost"]
        or str(retail_for(price,operation,grant["years"]))!=grant["retail"]):
        raise RegistrationRefused("Price changed. Request a new quote.")
    row,_=load(grant["route"])
    require_domain(name,row.adapter_key)
    if price.is_premium or price.local_presence_required or price.requires_id_protection or price.requires_dnssec: raise RegistrationRefused()
    if operation=="transfer" and row.adapter_key not in ("resellerclub","namecheap",*ASYNC_REGISTRARS): raise RegistrationRefused()
    if grant["years"]!=1 and row.adapter_key not in ("cloudflare-registrar-live","namecheap"): raise RegistrationRefused()
    if row.adapter_key == "spaceship":
        if privacy is not True or grant.get("privacy_required") is not True:
            raise RegistrationRefused("Confirm domain privacy before ordering.")
        grant["privacy_consent"] = True
    if row.adapter_key in ASYNC_REGISTRARS:
        from providers.registrar_execution import validate_request
        validate_request(row.adapter_key,contact,auth_code if operation=="transfer" else None)
    if row.adapter_key=="namecheap":
        validate_namecheap_contact(contact)
        if operation=="transfer":
            from providers.namecheap_live import transfer_code,TRANSFER_TLDS
            if name.rsplit(".",1)[1] not in TRANSFER_TLDS: raise RegistrationRefused()
            transfer_code(auth_code)
    if row.adapter_key in ("resellerclub","namecheap",*ASYNC_REGISTRARS) and not policy(row):
        raise RegistrationRefused("Registrar authority unavailable.")
    if "nameservers" in grant:selected_nameservers(row,grant["nameservers"])
    prior=Domain.objects.select_for_update().filter(domain_name__iexact=name).first()
    if prior:
        if prior.client_id==user.pk and prior.status=="pending" and prior.order_item_id:
            saved=signing.loads(prior.metadata.get(KEY,{}).get("grant",""),salt=SALT)
            if all(saved.get(k)==v for k,v in grant.items()) and saved.get("contact_digest")==digest(contact):
                if operation=="transfer":
                    from .transfer_secret import open_code
                    if not hmac.compare_digest(open_code(prior),auth_code):
                        raise RegistrationRefused("Resume the existing transfer invoice.")
                invoices=list(Invoice.objects.filter(order_id=prior.order_item.order_id,client=user)[:2])
                if len(invoices)==1:
                    invoice=invoices[0]
                    return {"invoice_id":invoice.pk,"invoice_public_id":str(invoice.public_id),"domain":name,"state":"pending_payment"}
        raise RegistrationRefused("Domain already has an order.")
    order=Order.objects.create(client=user,status="pending_payment",currency="NGN",
        metadata={"billing_contact":billing_contact_snapshot(user)})
    item=OrderItem.objects.create(order=order,item_type="domain",product_id=0,plan_id=0,billing_cycle_id=0,
        domain_name=name,description=name+(" transfer" if operation=="transfer" else " registration")+f" ({grant['years']} year"+("s)" if grant["years"]!=1 else ")"),unit_price=Decimal(grant["retail"]),cycle_key=f"{grant['years']}yr",months=12*grant["years"])
    order.refresh_from_db()
    domain=Domain.objects.create(client=user,domain_name=name,tld=price.tld,order_item=item,registration_type=operation,
        registrar=row.adapter_key,status="pending",is_active=False,registration_date=None,
        auto_renew=False,registrant_contact=contact,metadata={KEY:{"state":"queued","grant":signing.dumps({**grant,"order":order.pk,"item":item.pk,"account_id":account_id(row),"contact_digest":digest(contact)},salt=SALT)}})
    if operation=="transfer":
        from .transfer_secret import seal
        domain.epp_code_encrypted=seal(domain,auth_code);domain.save(update_fields=["epp_code_encrypted","updated_at"])
    order.metadata={**order.metadata,KEY:{"domain_id":domain.pk,"item":item.pk}}
    order.save(update_fields=["metadata","updated_at"])
    invoice=Invoice.create_from_order(order)
    return {"invoice_id":invoice.pk,"invoice_public_id":str(invoice.public_id),"domain":name,"state":"pending_payment"}

def authority(domain,*,lock=False):
    entry=domain.metadata[KEY]
    grant=signing.loads(entry["grant"],salt=SALT)
    item=domain.order_item
    from .live_cart import claims_for
    if (digest(domain.registrant_contact)!=grant.get("contact_digest") or domain.management_kind!="registrar" or domain.registrar not in ("cloudflare-registrar-live","resellerclub","namecheap",*ASYNC_REGISTRARS) or domain.status!="pending"
        or not item or item.pk!=grant["item"] or item.order_id!=grant["order"] or item.item_type!="domain"
        or domain.registration_type!=grant.get("operation","register") or item.domain_name!=domain.domain_name or domain.domain_name!=grant["domain"] or domain.client_id!=grant["owner"]
        or item.order.client_id!=domain.client_id or not valid_years(grant["years"]) or item.months!=12*grant["years"] or item.quantity!=1 or str(item.subtotal)!=grant["retail"]
        or grant.get("currency")!="NGN" or item.order.currency!="NGN" or (grant["years"]!=1 and (domain.registrar not in ("cloudflare-registrar-live","namecheap") or domain.registration_type!="register"))
        or {"domain_id":domain.pk,"item":item.pk} not in claims_for(item.order)):
        raise RegistrationRefused("Registration authority changed.")
    invoices=Invoice.objects.filter(order_id=item.order_id,client_id=domain.client_id)
    if lock: invoices=invoices.select_for_update()
    invoices=list(invoices[:2])
    if len(invoices)!=1:
        raise RegistrationRefused("Exactly one invoice required.")
    invoice=invoices[0]
    payments=Transaction.objects.filter(invoice=invoice,transaction_type="payment",status="successful")
    if lock: payments=payments.select_for_update()
    payments=list(payments[:2])
    if len(payments)!=1 or payments[0].gateway.code not in ("paystack","flutterwave","monnify") or not payments[0].webhook_verified or payments[0].metadata.get("payment_mode")!="live":
        raise RegistrationRefused("Verified live payment required.")
    require_verified_settlement(invoice,payments[0])
    if invoice.total!=invoice.order.total or invoice.total!=sum(i.subtotal for i in invoice.order.items.all()):
        raise RegistrationRefused("Domain invoice changed.")
    return entry,grant,invoice

def transition(domain_id):
    try:
        if not enabled():
            return "held"
        domain=Domain.objects.select_related("order_item__order").get(pk=domain_id)
        entry,grant,invoice=authority(domain)
        row,secret,adapter=connector(grant["route"])
        if account_id(row)!=grant.get("account_id") or row.adapter_key!=domain.registrar:
            return "held"
        if row.adapter_key=="resellerclub":
            from .resellerclub_registration import advance
            return advance(domain,entry,grant,invoice,row,secret,adapter)
        if row.adapter_key in ASYNC_REGISTRARS:
            from .async_registration import advance
            return advance(domain,entry,grant,invoice,row,secret,adapter)
        if row.adapter_key=="namecheap":
            from .namecheap_registration import advance
            return advance(domain,entry,grant,invoice,row,secret,adapter)
        state=entry["state"]
        if state=="queued":
            proof=adapter.live_domain_check(domain.domain_name)
            if (proof.get("name")!=domain.domain_name or proof.get("registrable") is not True or proof.get("currency")!=grant["cost"]["currency"]
                or supplier_total(proof,grant["years"])>Decimal(grant["supplier_amount"])):
                return "held"
            if grant["years"]!=1 and (grant["years"] not in adapter.supported_registration_terms(domain.tld[1:],live=True) or Decimal(proof["registration_cost"])>Decimal(grant["cost"]["registration_cost"]) or Decimal(proof["renewal_cost"])>Decimal(grant["cost"]["renewal_cost"])):
                return "held"
            with transaction.atomic():
                # Invoice -> payment -> domain order is consistent with settlement.
                Invoice.objects.select_for_update().get(pk=invoice.pk)
                locked=Domain.objects.select_for_update().get(pk=domain.pk)
                fresh,g,inv=authority(locked,lock=True)
                IntegrationConnection.objects.select_for_update().get(pk=row.pk)
                if fresh!=entry or g!=grant or load(grant["route"])[1]!=secret:
                    raise RegistrationRefused("Registration authority changed.")
                entry={**entry,"state":"uncertain","reserved_at":timezone.now().isoformat()}
                locked.metadata={**locked.metadata,KEY:entry}
                locked.save(update_fields=["metadata","updated_at"])
                AuditLog.objects.create(actor=None,action="live_domain_registration_reserved",entity_type="Domain",
                    entity_id=str(locked.pk),entity_name=locked.domain_name,details={"order":grant["order"],"connection":str(row.pk)})
            # The uncertain state MUST commit before the external mutation.
            if load(grant["route"])[1]!=secret:
                return "held"
            registrar_request(row.public_settings["account_id"],secret,domain.domain_name,"create",domain.registrant_contact,**({"years":grant["years"]} if grant["years"]!=1 else {}))
        elif state!="uncertain":
            return "held"
        workflow=registrar_request(row.public_settings["account_id"],secret,domain.domain_name,"status")
        if workflow["state"] in ("action_required","failed"):
            with transaction.atomic():
                locked=Domain.objects.select_for_update().get(pk=domain.pk)
                if locked.metadata.get(KEY)==entry:
                    locked.metadata={**locked.metadata,KEY:{**entry,"state":"review","provider_state":workflow["state"]}}
                    locked.save(update_fields=["metadata","updated_at"])
            return "held"
        if workflow["state"]!="succeeded":
            return "held"
        proof=adapter.live_registration_readback(domain.domain_name)
        created=parse_datetime(proof.get("registered_at") or "")
        expires=parse_datetime(proof.get("expires_at") or "")
        reserved=parse_datetime(entry["reserved_at"])
        if (proof.get("status")!="active" or not created or not expires or not reserved
            or created.utcoffset() is None or expires.utcoffset() is None or created<reserved-timedelta(minutes=5)
            or created>timezone.now()+timedelta(minutes=5) or expires<created+relativedelta(years=grant["years"])-timedelta(days=1)):
            return "held"
        with transaction.atomic():
            Invoice.objects.select_for_update().get(pk=invoice.pk)
            locked=Domain.objects.select_for_update().get(pk=domain.pk)
            fresh,g,inv=authority(locked,lock=True)
            if fresh!=entry or g!=grant or load(grant["route"])[1]!=secret:
                return "held"
            locked.registration_date=created
            locked.expiry_date=expires
            locked.next_due_date=expires
            locked.status="active"
            locked.is_active=True
            locked.provider_domain_id=locked.domain_name
            locked.metadata={**locked.metadata,KEY:{**entry,"state":"confirmed","confirmed_at":timezone.now().isoformat(),
                "registrant_verification":"supplier_confirmation_required"}}
            locked.save()
            order=Order.objects.select_for_update().get(pk=grant["order"])
            from .live_cart import finish_domain_order
            finish_domain_order(order)
            AuditLog.objects.create(actor=None,action="live_domain_registration_confirmed",entity_type="Domain",
                entity_id=str(locked.pk),entity_name=locked.domain_name,details={"order":order.pk,"expires_at":expires.isoformat()})
            from settings_registry.mail_events import queue_domain
            queue_domain(locked)
        return "processed"
    except (RegistrationRefused,SettlementNotVerified,ResellerClubUnavailable,CloudflareINT01Denied,VaultUnavailable,DatabaseError,KeyError,TypeError,ValueError,InvalidOperation,signing.BadSignature,
        Domain.DoesNotExist,IntegrationConnection.DoesNotExist,IntegrationCredentialVersion.DoesNotExist,Invoice.DoesNotExist,Order.DoesNotExist):
        return "held"

def reconcile_confirmed(domain_id):
    """Refresh expiry/status only from the same paid supplier resource."""
    try:
        domain=Domain.objects.get(pk=domain_id,registrar__in=("cloudflare-registrar-live","resellerclub","namecheap",*ASYNC_REGISTRARS),management_kind="registrar")
        if domain.registrar in ("resellerclub","namecheap",*ASYNC_REGISTRARS):
            from .resellerclub_lifecycle import reconcile
            return reconcile(domain)
        entry=domain.metadata[KEY]
        grant=signing.loads(entry["grant"],salt=SALT)
        if (entry.get("state")!="confirmed" or domain.provider_domain_id!=domain.domain_name
            or grant["domain"]!=domain.domain_name or grant["owner"]!=domain.client_id
            or not domain.order_item_id or grant["item"]!=domain.order_item_id
            or grant["order"]!=domain.order_item.order_id):
            return "held"
        row,secret,adapter=connector(grant["route"])
        if row.public_settings["account_id"]!=grant.get("account_id"):
            return "held"
        proof=adapter.live_registration_readback(domain.domain_name)
        created=parse_datetime(proof.get("registered_at") or "")
        expires=parse_datetime(proof.get("expires_at") or "")
        if (proof.get("domain_name")!=domain.domain_name or not created or not expires
            or created.utcoffset() is None or expires.utcoffset() is None
            or created!=domain.registration_date or expires<=created):
            return "held"
        state=proof.get("status")
        if state not in ("active","expired","suspended","redemption_period","pending_delete"):
            return "held"
        local="active" if state=="active" and expires>timezone.now() else ("suspended" if state=="suspended" else "expired")
        with transaction.atomic():
            locked=Domain.objects.select_for_update().get(pk=domain.pk)
            IntegrationConnection.objects.select_for_update().get(pk=row.pk)
            if (locked.metadata.get(KEY)!=entry or locked.client_id!=domain.client_id
                or locked.provider_domain_id!=domain.provider_domain_id or locked.registration_date!=created
                or load(grant["route"])[1]!=secret):
                return "held"
            changed=locked.expiry_date!=expires or locked.status!=local or locked.is_active!=(local=="active")
            locked.expiry_date=expires
            locked.next_due_date=expires
            locked.status=local
            locked.is_active=local=="active"
            locked.metadata={**locked.metadata,KEY:{**entry,"supplier_status":state,
                "last_reconciled_at":timezone.now().isoformat(),"reconcile_after":(timezone.now()+timedelta(hours=12)).isoformat()}}
            locked.save(update_fields=["expiry_date","next_due_date","status","is_active","metadata","updated_at"])
            if changed:
                AuditLog.objects.create(actor=None,action="live_domain_registration_reconciled",entity_type="Domain",
                    entity_id=str(locked.pk),entity_name=locked.domain_name,details={"supplier_status":state,"expires_at":expires.isoformat()})
            if changed and local=="expired" and state in ("expired","redemption_period","pending_delete") and expires<=timezone.now():
                from settings_registry.mail_events import queue_domain_expired
                AuditLog.objects.create(actor=None,action="domain_expiry_verified",entity_type="Domain",entity_id=str(locked.pk),
                    entity_name=locked.domain_name,details={"expiry":int(expires.timestamp()),"supplier_status":state})
                queue_domain_expired(locked)
        return "processed"
    except (RegistrationRefused,ResellerClubUnavailable,CloudflareINT01Denied,VaultUnavailable,DatabaseError,KeyError,TypeError,ValueError,
            signing.BadSignature,Domain.DoesNotExist,IntegrationConnection.DoesNotExist,IntegrationCredentialVersion.DoesNotExist):
        return "held"

def run_due():
    if not enabled():
        return None
    row=Domain.objects.filter(status="pending",registrar__in=("cloudflare-registrar-live","resellerclub","namecheap",*ASYNC_REGISTRARS),order_item__order__status="paid",
        metadata__live_domain_registration_v1__state__in=("queued","uncertain")).order_by("updated_at","pk").first()
    if not row:return None
    result=transition(row.pk)
    if result=="held":
        Domain.objects.filter(pk=row.pk,status="pending").update(updated_at=timezone.now())
    return result

def run_due_confirmed():
    if not enabled():return None
    confirmed=Domain.objects.filter(registrar__in=("cloudflare-registrar-live","resellerclub","namecheap",*ASYNC_REGISTRARS),management_kind="registrar",
        metadata__live_domain_registration_v1__state="confirmed").filter(
            Q(metadata__live_domain_registration_v1__reconcile_after__isnull=True)|
            Q(metadata__live_domain_registration_v1__reconcile_after__lte=timezone.now().isoformat())
        ).order_by("updated_at","pk").first()
    if not confirmed:
        return None
    result=reconcile_confirmed(confirmed.pk)
    if result=="held":
        with transaction.atomic():
            locked=Domain.objects.select_for_update().get(pk=confirmed.pk)
            if locked.metadata.get(KEY)==confirmed.metadata.get(KEY):
                locked.metadata={**locked.metadata,KEY:{**locked.metadata[KEY],
                    "reconcile_after":(timezone.now()+timedelta(hours=1)).isoformat()}}
                locked.save(update_fields=["metadata","updated_at"])
    return result

def published_checkout_ready(name, price):
    """Configuration eligibility shared by public lookup and authenticated checkout.

    The actual quote still repeats supplier availability and cost verification.
    """
    try:
        if not enabled() or price is None or price.status != "active":
            return False
        name = require_domain(name)
        if name.count(".") != 1:
            return False
        gateway = next((g for g in PaymentGateway.objects.filter(code__in=("paystack","flutterwave","monnify"),status="active",test_mode=False) if resolve_live_key(g)),None)
        route = price.metadata.get("published_registrar")
        cost = price.metadata.get("published_registrar_cost_v1")
        if (not gateway or not resolve_live_key(gateway) or not isinstance(route, dict) or not isinstance(cost, dict)
                or route.get("revision") != cost.get("revision") or price.register_price <= 0):
            return False
        row, _ = load(route)
        require_domain(name, row.adapter_key)
        return not (price.is_premium or price.local_presence_required or price.requires_id_protection or price.requires_dnssec)
    except (ResellerClubUnavailable, CloudflareINT01Denied, VaultUnavailable, DatabaseError, KeyError, TypeError, ValueError,
            IntegrationConnection.DoesNotExist, IntegrationCredentialVersion.DoesNotExist):
        return False


def checkout_readiness(user,name):
    """Local configuration check, not an availability or price promise."""
    if not enabled() or user.role!="client" or not user.is_active or not user.email_verified_at:
        return {"available":False}
    try:
        name=require_domain(name)
        if name.count(".")!=1:
            return {"available":False}
        existing=Domain.objects.filter(domain_name__iexact=name,client_id=user.pk,registrar__in=("cloudflare-registrar-live","resellerclub","namecheap",*ASYNC_REGISTRARS),status="pending").first()
        if existing and existing.order_item_id:
            invoice=Invoice.objects.filter(order_id=existing.order_item.order_id,client_id=user.pk).first()
            if invoice:
                return {"available":True,"invoice_public_id":str(invoice.public_id)}
        price=TLDPricing.objects.filter(tld="."+name.rsplit(".",1)[1],status="active").first()
        available=published_checkout_ready(name, price)
        from .tld_pricing_admin import published_registration_terms
        terms=published_registration_terms(price) if available else {}
        options=nameserver_options(load(price.metadata["published_registrar"])[0]) if available else {"custom":False,"default":[]}
        return {"available":available,"nameserver_options":options,**({"registration_terms":[1,*sorted(int(k) for k in terms)]} if terms else {})}
    except (DatabaseError, KeyError, TypeError, ValueError, ResellerClubUnavailable, CloudflareINT01Denied, VaultUnavailable, IntegrationConnection.DoesNotExist, IntegrationCredentialVersion.DoesNotExist):
        return {"available":False}

@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([DomainPurchaseThrottle])
def registration_checkout(request):
    if request.method=="GET":
        return Response(checkout_readiness(request.user,request.query_params.get("domain","")),headers=HEADERS)
    data=request.data
    try:
        if isinstance(data,dict) and "domain" in data and set(data)<={"domain","operation","years","nameservers"}:
            return Response(quote(request.user,data["domain"],data.get("operation","register"),data.get("years",1),data.get("nameservers")),headers=HEADERS)
        if isinstance(data,dict) and {"quote","contact","consent"} <= set(data) <= {"quote","contact","consent","auth_code","privacy"} and data["consent"] is True:
            return Response(accept(request.user,data["quote"],data["contact"],data.get("auth_code"),privacy=data.get("privacy")),status=201,headers=HEADERS)
        raise RegistrationRefused("Review the registration terms and registrant contact.")
    except (RegistrationRefused,ResellerClubUnavailable,CloudflareINT01Denied,VaultUnavailable,DatabaseError,KeyError,TypeError,ValueError,InvalidOperation,DjangoValidationError,signing.BadSignature,
        TLDPricing.DoesNotExist,IntegrationConnection.DoesNotExist,IntegrationCredentialVersion.DoesNotExist):
        raise ValidationError("Live registration is unavailable or the quote needs renewal. No new charge was initiated.") from None
