"""Namecheap standard registrations using the existing paid order authority."""
from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from dateutil.relativedelta import relativedelta
from audit.models import AuditLog
from billing.models import Invoice
from orders.models import Order
from providers.connection_models import IntegrationConnection
from providers.registrar_live_policy import load
from .models import Domain, DomainNameserver
from .live_registration import KEY, authority, RegistrationRefused, selected_nameservers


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
    if grant.get("operation") != "register" or grant["years"] != 1:
        return "held"
    delegation = selected_nameservers(row, grant.get("nameservers"))
    if entry["state"] == "queued":
        proof = adapter.live_domain_check(name)
        limit = Decimal(grant["supplier_amount"])
        if (proof.get("name") != name or proof.get("registrable") is not True
                or proof.get("currency") != grant["cost"]["currency"]
                or Decimal(proof["registration_cost"]) > limit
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
        receipt = adapter.register(name, domain.registrant_contact, delegation, limit)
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
            or expires < created + relativedelta(years=1) - timedelta(days=1)
            or set(proof["nameservers"]) != set(delegation)):
        return "held"
    with transaction.atomic():
        locked = _locked(domain, entry, grant, invoice, row, secret)
        locked.registration_date = created
        locked.expiry_date = expires
        locked.next_due_date = expires
        locked.status = "active"
        locked.is_active = True
        locked.provider_domain_id = receipt["domain_id"]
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
            details={"order": order.pk, "provider_order": receipt["order_id"], "expires_at": expires.isoformat()})
        from settings_registry.mail_events import queue_domain
        queue_domain(locked)
    return "processed"
