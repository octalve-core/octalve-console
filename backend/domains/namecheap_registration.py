"""Namecheap standard registrations using the existing paid order authority."""
from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables
from dateutil.relativedelta import relativedelta
from audit.models import AuditLog
from billing.models import Invoice
from orders.models import Order
from providers.connection_models import IntegrationConnection
from providers.registrar_live_policy import load
from .models import Domain, DomainNameserver
from .live_registration import KEY, authority, RegistrationRefused, selected_nameservers, supplier_total


def _locked(domain, entry, grant, invoice, row, secret):
    Invoice.objects.select_for_update().get(pk=invoice.pk)
    locked = Domain.objects.select_for_update().get(pk=domain.pk)
    current, g, _ = authority(locked, lock=True)
    IntegrationConnection.objects.select_for_update().get(pk=row.pk)
    if current != entry or g != grant or load(grant["route"])[1] != secret:
        raise RegistrationRefused("Registrar authority changed.")
    return locked


def advance(domain, entry, grant, invoice, row, secret, adapter):
    name = domain.domain_name
    if grant.get("operation") == "transfer":
        return advance_transfer(domain,entry,grant,invoice,row,secret,adapter)
    if grant.get("operation") != "register":
        return "held"
    delegation = selected_nameservers(row, grant.get("nameservers"))
    if entry["state"] == "queued":
        proof = adapter.live_domain_check(name)
        limit = Decimal(grant["supplier_amount"])
        if (proof.get("name") != name or proof.get("registrable") is not True
                or proof.get("currency") != grant["cost"]["currency"]
                or (grant["years"] != 1 and str(grant["years"]) not in proof.get("registration_term_costs", {}))
                or supplier_total(proof, grant["years"]) > limit
                or adapter.balance(proof["currency"]) < limit or not adapter.absent(name)):
            return "held"
        with transaction.atomic():
            locked = _locked(domain, entry, grant, invoice, row, secret)
            entry = {**entry, "state": "uncertain", "reserved_at": timezone.now().isoformat()}
            locked.metadata = {**locked.metadata, KEY: entry}
            locked.save(update_fields=["metadata", "updated_at"])
            AuditLog.objects.create(actor=None, action="live_domain_registration_reserved", entity_type="Domain",
                entity_id=str(domain.pk), entity_name=name, details={"order": grant["order"], "connection": str(row.pk)})
        # Never resubmit after the reservation, including a response timeout.
        if load(grant["route"])[1] != secret:
            return "held"
        receipt = adapter.register(name, domain.registrant_contact, delegation, limit, **({"years":grant["years"]} if grant["years"]!=1 else {}))
        with transaction.atomic():
            locked = _locked(domain, entry, grant, invoice, row, secret)
            entry = {**entry, "namecheap_receipt": receipt}
            locked.metadata = {**locked.metadata, KEY: entry}
            locked.save(update_fields=["metadata", "updated_at"])
            AuditLog.objects.create(actor=None, action="namecheap_registration_receipt", entity_type="Domain",
                entity_id=str(domain.pk), entity_name=name, details=receipt)
        return "processed"
    if entry["state"] != "uncertain" or not entry.get("namecheap_receipt"):
        # No receipt: require supplier investigation, never adopt a guessed
        # resource or replay a potentially charged operation.
        return "held"
    receipt = entry["namecheap_receipt"]
    proof = adapter.domain_details(name, receipt["domain_id"], domain.registrant_contact)
    created = parse_datetime(proof["registered_at"])
    expires = parse_datetime(proof["expires_at"])
    reserved = parse_datetime(entry["reserved_at"])
    if (proof["status"] != "Active" or not created or not expires or not reserved
            or abs((created.date() - reserved.date()).days) > 1
            or expires < created + relativedelta(years=grant["years"]) - timedelta(days=1)
            or set(proof["nameservers"]) != set(delegation)):
        return "held"
    return _confirm(domain,entry,grant,invoice,row,secret,receipt["domain_id"],receipt["order_id"],proof,created,expires)


def _record(domain,entry,grant,invoice,row,secret,updates,action):
    with transaction.atomic():
        locked=_locked(domain,entry,grant,invoice,row,secret)
        new={**entry,**updates}
        locked.metadata={**locked.metadata,KEY:new}
        locked.save(update_fields=["metadata","updated_at"])
        AuditLog.objects.create(actor=None,action=action,entity_type="Domain",entity_id=str(locked.pk),
            entity_name=locked.domain_name,details={"order":grant["order"],**({"transfer_request_id":new["transfer_request_id"]} if new.get("transfer_request_id") else {})})
        if updates.get("transfer_request_id"):
            from settings_registry.mail_events import queue_transfer_pending
            queue_transfer_pending(locked)
    return new


@sensitive_variables("secret","code")
def advance_transfer(domain,entry,grant,invoice,row,secret,adapter):
    from .transfer_secret import open_code
    name=domain.domain_name
    if grant["years"]!=1:
        return "held"
    delegation=selected_nameservers(row,grant.get("nameservers"))
    if entry["state"]=="queued":
        proof=adapter.standard_transfer(name)
        limit=Decimal(grant["supplier_amount"])
        if (proof.get("name")!=name or proof.get("registrable") is not True or
                proof.get("currency")!=grant["cost"]["currency"] or
                Decimal(proof["transfer_cost"])>limit or adapter.balance(proof["currency"])<limit or
                not adapter.absent(name) or adapter.transfer_rows(name,in_progress=True)):
            return "held"
        # Validate the encrypted code before reserving the only chargeable call.
        code=open_code(domain)
        entry=_record(domain,entry,grant,invoice,row,secret,
            {"state":"uncertain","reserved_at":timezone.now().isoformat()},"namecheap_transfer_reserved")
        if load(grant["route"])[1]!=secret:
            return "held"
        receipt=adapter.transfer(name,code,limit)
        _record(domain,entry,grant,invoice,row,secret,
            {"namecheap_transfer_receipt":receipt,"transfer_request_id":receipt["transfer_id"]},"namecheap_transfer_receipt")
        return "processed"
    if entry["state"]!="uncertain" or not entry.get("namecheap_transfer_receipt"):
        return "held"
    receipt=entry["namecheap_transfer_receipt"]
    transfer=adapter.transfer_readback(name,receipt)
    if transfer["state"]=="review":
        _record(domain,entry,grant,invoice,row,secret,{"state":"review","provider_state":"transfer_cancelled"},"namecheap_transfer_review")
        return "held"
    if transfer["state"]!="completed":
        return "held"
    # Transfer creation cannot set contacts: never adopt a domain whose
    # supplier registrant does not match the customer-supplied contact.
    proof=adapter.domain_details(name,transfer["domain_id"],domain.registrant_contact)
    created=parse_datetime(proof["registered_at"])
    expires=parse_datetime(proof["expires_at"])
    if (proof["status"]!="Active" or not created or not expires or
            created>timezone.now()+timedelta(days=1) or expires<=timezone.now() or expires<=created):
        return "held"
    if set(proof["nameservers"])!=set(delegation):
        # An explicit customer delegation can be applied only after transfer
        # completion and contact identity proof, once, never by blind replay.
        if entry.get("namecheap_transfer_delegation_reserved"):
            return "held"
        _record(domain,entry,grant,invoice,row,secret,{"namecheap_transfer_delegation_reserved":True},"namecheap_transfer_delegation_reserved")
        if load(grant["route"])[1]==secret:
            adapter.change_nameservers(name,delegation)
        return "processed"
    return _confirm(domain,entry,grant,invoice,row,secret,transfer["domain_id"],receipt["order_id"],proof,created,expires)


def _confirm(domain,entry,grant,invoice,row,secret,provider_id,order_id,proof,created,expires):
    name=domain.domain_name
    with transaction.atomic():
        locked = _locked(domain, entry, grant, invoice, row, secret)
        locked.registration_date = created
        locked.expiry_date = expires
        locked.next_due_date = expires
        locked.status = "active"
        locked.is_active = True
        locked.provider_domain_id = provider_id
        locked.epp_code = None
        locked.epp_code_encrypted = None
        locked.metadata = {**locked.metadata, KEY: {**entry, "state": "confirmed",
            "confirmed_at": timezone.now().isoformat(), "registrant_verification": proof["registrant_verification"],
            "supplier_date_precision": "day", "delegation_verified": True}}
        locked.save()
        DomainNameserver.objects.filter(domain=locked).delete()
        DomainNameserver.objects.bulk_create([DomainNameserver(domain=locked, hostname=ns, sort_order=i)
                                              for i, ns in enumerate(proof["nameservers"])])
        order = Order.objects.select_for_update().get(pk=grant["order"])
        from .live_cart import finish_domain_order
        finish_domain_order(order)
        AuditLog.objects.create(actor=None, action="live_domain_registration_confirmed", entity_type="Domain",
            entity_id=str(locked.pk), entity_name=name,
            details={"order": order.pk, "provider_order": order_id, "expires_at": expires.isoformat()})
        from settings_registry.mail_events import queue_domain
        queue_domain(locked)
    return "processed"
