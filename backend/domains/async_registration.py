"""Use the same paid grant, locking order and fulfillment transaction as Namecheap."""
from datetime import timedelta
from decimal import Decimal
from dateutil.relativedelta import relativedelta
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables
from providers.registrar_execution import validate_request, check
from providers.registrar_live_policy import load
from .live_registration import selected_nameservers
from .namecheap_registration import _record, _confirm
from .transfer_secret import open_code


@sensitive_variables()
def advance(domain, entry, grant, invoice, row, secret, adapter):
    check(not transaction.get_connection().in_atomic_block and grant["years"] == 1)
    op, name = grant["operation"], domain.domain_name
    check(op in ("register", "transfer"))
    delegation = selected_nameservers(row, grant["nameservers"])
    args = (domain, entry, grant, invoice, row, secret)
    if entry["state"] == "queued":
        quote = adapter.standard_transfer(name) if op == "transfer" else adapter.live_domain_check(name)
        limit = Decimal(grant["supplier_amount"])
        check(quote["name"] == name and quote["registrable"] is True and quote["currency"] == grant["cost"]["currency"])
        check(0 < Decimal(quote["transfer_cost" if op == "transfer" else "registration_cost"]) <= limit
              and adapter.purchase_allowed(quote["currency"], limit))
        code = open_code(domain) if op == "transfer" else None
        validate_request(row.adapter_key, domain.registrant_contact, code)
        privacy = {}
        if row.adapter_key == "spaceship":
            check(grant.get("privacy_required") is True and grant.get("privacy_consent") is True)
            privacy = {"consent": True}
        reserved = _record(*args, {"state": "uncertain", "reserved_at": timezone.now().isoformat()},
                           "live_domain_" + op + "_reserved")
        check(load(grant["route"])[1] == secret)
        receipt = adapter.submit(name, domain.registrant_contact, delegation, code, **privacy)
        updates = {"supplier_receipt": receipt}
        if op == "transfer":
            updates["transfer_request_id"] = receipt["id"]
        _record(domain, reserved, grant, invoice, row, secret, updates, "live_domain_" + op + "_accepted")
        return "processed"
    # A lost receipt is a manual investigation. Never replay an uncertain charge.
    receipt = entry.get("supplier_receipt")
    if entry["state"] != "uncertain" or not receipt or not adapter.complete(name, receipt, op):
        return "held"
    proof = adapter.domain_details(name, receipt["contact"], domain.registrant_contact)
    created, expires = parse_datetime(proof["registered_at"]), parse_datetime(proof["expires_at"])
    reserved = parse_datetime(entry["reserved_at"])
    check(created and expires and reserved and not timezone.is_naive(created) and not timezone.is_naive(expires)
          and created < timezone.now() + timedelta(days=1) and expires > timezone.now()
          and proof["status"] == "Active" and proof["auto_renew"] is False and proof["premium"] is False
          and proof["registrant_email"] == domain.registrant_contact["email"])
    if op == "register":
        check(abs((created.date() - reserved.date()).days) <= 1
              and expires >= created + relativedelta(years=1) - timedelta(days=1))
    if set(proof["nameservers"]) != set(delegation):
        if entry.get("delegation_dispatched"):
            return "held"
        _record(*args, {"delegation_dispatched": True}, "live_domain_delegation_reserved")
        check(load(grant["route"])[1] == secret)
        adapter.change_nameservers(name, delegation)
        return "processed"
    return _confirm(*args, receipt["contact"], receipt["id"], proof, created, expires)
