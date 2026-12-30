"""Single-dispatch VPS fulfillment with independent readback and credential rebinding."""
import hashlib
import re
import uuid
from decimal import Decimal
from types import SimpleNamespace
from django.db import transaction, DatabaseError
from django.utils import timezone
from audit.models import AuditLog
from billing.models import Invoice
from orders.models import Order, OrderItem
from payments.models import Transaction
from providers.compute_api import require, public_key
from providers.compute_inventory import approved, client, connection, enabled, ERRORS
from providers.models import Provider, ProviderPackage
from services.models import Service, ServiceActionLog
from services.renewals import MONTHS, seal, unseal, end_of_term, RenewalRefused
from .authority import require_verified_settlement

INTENT = "compute_order_v1"
ATTEMPT = "compute_attempt_v1"
RESOURCE = "compute_resource_v1"
FENCE = "hosting_lifecycle_v1"
FAILURES = ERRORS + (Order.DoesNotExist, OrderItem.DoesNotExist, Invoice.DoesNotExist, Service.DoesNotExist,
                     Transaction.DoesNotExist, Transaction.MultipleObjectsReturned, Invoice.MultipleObjectsReturned)


def identity(invoice, item):
    return {"item": item.pk, "plan": item.plan_id, "product": item.product_id,
            "order": invoice.order_id, "customer": invoice.client_id, "invoice": invoice.pk,
            "cycle": item.cycle_key, "months": item.months, "amount": format(invoice.total, ".2f"),
            "unit": format(item.unit_price, ".2f"), "currency": invoice.currency,
            "ssh": public_key(item.config["ssh_public_key"]), "offer": item.config["catalog_offer_snapshot"]}


def bind_order(invoice, item, policy):
    grant = {**identity(invoice, item), "policy": policy, "marker": "oc-" + uuid.uuid4().hex}
    OrderItem.objects.filter(pk=item.pk).update(metadata={INTENT: seal(grant, INTENT)})


def validate(invoice, item):
    order = invoice.order
    grant = unseal(item.metadata[INTENT], INTENT)
    require(item.quantity == 1 and item.item_type == "vps" and item.order_id == order.pk
            and order.source == "web" and order.client_id == invoice.client_id and order.client.is_active
            and invoice.total == order.total and invoice.currency == order.currency == "NGN"
            and item.months == MONTHS[item.cycle_key] and order.items.count() == 1
            and all(grant.get(k) == v for k, v in identity(invoice, item).items()))
    package = ProviderPackage.objects.select_related("provider").get(pk=grant["policy"]["inventory"])
    policy, row = approved(package)
    require(policy == grant["policy"] and grant["offer"]["technical_package_id"] == policy["package"]
            and grant["offer"]["supplier_provider_id"] == policy["provider"]
            and invoice.total >= Decimal(package.pricing["cycles"][item.cycle_key]))
    return grant, row


def payment_ready(invoice):
    try:
        if invoice.order.source == "renewal":
            from services.renewals import KEY, _original
            p = unseal(invoice.metadata[KEY], KEY)
            service = Service.objects.get(pk=p["service"], client_id=invoice.client_id, service_type="vps")
            proof = _original(service, allow_suspended=True)
            return (enabled() and p["order"] == invoice.order_id and p["invoice"] == invoice.pk
                    and p["owner"] == invoice.client_id and p["binding"] == proof.binding_ref
                    and p["account_digest"] == proof.account_digest and p["start"] == service.next_due_date.isoformat()
                    and Decimal(p["total"]) == invoice.total and invoice.order.metadata[KEY] == invoice.metadata[KEY])
        item = invoice.order.items.get(item_type="vps")
        validate(invoice, item)
        return ATTEMPT not in item.metadata
    except FAILURES + (OrderItem.MultipleObjectsReturned,):
        return False


def locked(pk):
    item = OrderItem.objects.select_for_update().get(pk=pk)
    order = Order.objects.select_for_update().get(pk=item.order_id)
    invoice = Invoice.objects.select_for_update().get(order=order)
    invoice.order = order
    payment = Transaction.objects.select_for_update().get(invoice=invoice, status="successful", transaction_type="payment")
    require_verified_settlement(invoice, payment)
    require(payment.webhook_verified and payment.metadata.get("payment_mode") == "live"
            and payment.metadata.get("provider_api_verified") is True
            and payment.provider_reference and payment.metadata.get("verified_remote_id") == payment.provider_reference
            and not Transaction.objects.filter(invoice=invoice, metadata__financial_exception_review_required=True).exists()
            and not Service.objects.filter(order_item=item).exists())
    connection(unseal(item.metadata[INTENT], INTENT)["policy"]["connection"], lock=True)
    grant, row = validate(invoice, item)
    return item, invoice, grant, row


def attempt(item, grant):
    if ATTEMPT not in item.metadata:
        return None
    receipt = unseal(item.metadata[ATTEMPT], ATTEMPT)
    require(receipt["intent"] == grant)
    return receipt


def remember(item, grant, instance=""):
    receipt = seal({"intent": grant, "instance": instance}, ATTEMPT)
    OrderItem.objects.filter(pk=item.pk).update(metadata={**item.metadata, ATTEMPT: receipt}, updated_at=timezone.now())


def advance(pk):
    # Never hold DB locks over remote I/O. The second lock commits BEFORE POST.
    require(not transaction.get_connection().in_atomic_block)
    with transaction.atomic():
        item, _, grant, row = locked(pk)
        prior = attempt(item, grant)
    api = client(row)
    spec, marker = grant["policy"]["spec"], grant["marker"]
    if prior is None:
        require(api.quote(spec["sku"], spec["region"]) == spec)
        key_id = api._key(marker, grant["ssh"])
        with transaction.atomic():
            item, _, current, _ = locked(pk)
            require(current == grant and attempt(item, current) is None)
            remember(item, grant)
        instance = api.create(spec, marker, key_id)
    else:
        instance = prior["instance"] or api.lookup(marker)
    if not prior or not prior["instance"]:
        with transaction.atomic():
            item, _, current, _ = locked(pk)
            require(current == grant and attempt(item, current)["instance"] in ("", instance))
            remember(item, grant, instance)
    state, ip = api.inspect(spec, marker, instance)
    require(state == "active")
    with transaction.atomic():
        item, invoice, current, _ = locked(pk)
        require(current == grant and attempt(item, current)["instance"] == instance)
        policy = grant["policy"]
        require(not Service.objects.filter(provider_id=policy["provider"], provider_identifier=instance).exists())
        now = timezone.now()
        service = Service.objects.create(client_id=invoice.client_id, order_item=item, order=invoice.order,
            invoice=invoice, product_id=item.product_id, plan_id=item.plan_id, provider_id=policy["provider"],
            service_type="vps", label="Ubuntu 24.04 · " + ip, provider_identifier=instance,
            provider_package_id=policy["package"], status="active", activated_at=now, billing_cycle=item.cycle_key,
            currency=invoice.currency, amount=Decimal(grant["offer"]["price"]), next_due_date=end_of_term(now, item.months, now.day))
        payload = {**resource_identity(service), "connection": str(row.pk), "version": row.current_version,
                   "vendor": row.adapter_key, "spec": spec, "marker": marker, "ip": ip}
        service.metadata = {RESOURCE: seal(payload, RESOURCE), "renewal_calendar_anchor": now.day}
        service.save(update_fields=["metadata"])
        invoice.order.mark_provisioned()
        ServiceActionLog.objects.create(service=service, action="provision", is_automatic=True, success=True,
                                        details={"verified": True, "invoice_id": invoice.pk})
        from settings_registry.mail_authority import _transactional_event
        _transactional_event(f"vps_ready:v1:{service.pk}", "vps_ready", service.client, {
            "service.label": service.label, "service.renewal_date": service.next_due_date.date().isoformat(),
            "invoice.number": str(invoice.invoice_number)})
        return True


def run_due(limit=1):
    result = {"compute_completed": 0, "compute_held": 0}
    if not enabled():
        return result
    rows = OrderItem.objects.filter(item_type="vps", order__status="paid", order__source="web",
                                    metadata__has_key=INTENT)
    # Retry lookups, never repeat the create call. Move held items to the back.
    for pk in list(rows.order_by("updated_at", "pk").values_list("pk", flat=True)[:limit]):
        try:
            advance(pk)
            result["compute_completed"] += 1
        except FAILURES + (DatabaseError,):
            OrderItem.objects.filter(pk=pk).update(updated_at=timezone.now())
            result["compute_held"] += 1
    return result


def resource_identity(service):
    return {"service": service.pk, "order": service.order_id, "item": service.order_item_id,
            "invoice": service.invoice_id, "owner": service.client_id, "provider": service.provider_id,
            "package": service.provider_package_id, "instance": service.provider_identifier,
            "plan": service.plan_id, "product": service.product_id, "cycle": service.billing_cycle}


def resource(service):
    p = unseal(service.metadata[RESOURCE], RESOURCE)
    require(service.service_type == "vps" and all(p.get(k) == v for k, v in resource_identity(service).items()))
    return p


def binding(service):
    try:
        p = resource(service)
        row = connection(p["connection"])
        require(row.current_version == p["version"] and row.adapter_key == p["vendor"])
        provider = Provider.objects.get(pk=service.provider_id, status="active", test_mode=False,
                                        config__compute_connection_id=str(row.pk))
        proof = SimpleNamespace(binding_ref=p["instance"], account_digest=hashlib.sha256(p["marker"].encode()).hexdigest())
        return proof, provider, row
    except FAILURES:
        raise RenewalRefused("Refresh the server credential binding.") from None


def reauthorize(row, api, reference, actor):
    service = Service.objects.filter(public_reference=reference, service_type="vps", status__in=("active", "suspended")).first()
    require(service and service.metadata.get(FENCE, {}).get("state") != "dispatched_uncertain")
    p = resource(service)
    require(p["connection"] == str(row.pk) and p["vendor"] == row.adapter_key and row.current_version > p["version"])
    require(api.inspect(p["spec"], p["marker"], p["instance"]) == (service.status, p["ip"]))
    with transaction.atomic():
        current = Service.objects.select_for_update().get(pk=service.pk)
        require(resource(current) == p and current.status == service.status and current.metadata.get(FENCE, {}).get("state") != "dispatched_uncertain")
        require(connection(row.pk, lock=True).current_version == row.current_version)
        current.metadata[RESOURCE] = seal({**p, "version": row.current_version}, RESOURCE)
        current.save(update_fields=["metadata", "updated_at"])
        AuditLog.objects.create(actor=actor, action="compute_resource_reauthorized", entity_type="Service",
            entity_id=str(service.pk), entity_name=service.public_reference,
            details={"connection": str(row.pk), "version": row.current_version, "previous": p["version"]})
    return {"service": service.public_reference, "credential_version": row.current_version}


class Power:
    def __init__(self, service, row):
        self.api, self.p = client(row), resource(service)
        self.reason = ""
        pending = service.metadata.get(FENCE, {})
        if pending.get("state") == "dispatched_uncertain":
            self.reason = unseal(pending["grant"], FENCE)["marker"]
        elif service.status == "suspended":
            self.reason = unseal(service.metadata["nonpayment_suspension"], FENCE)["marker"]

    def lifecycle_state(self):
        p = self.p
        state, address = self.api.inspect(p["spec"], p["marker"], p["instance"])
        require(address == p["ip"])
        return {"state": state, "reason": self.reason if state == "suspended" else ""}

    def lifecycle_write(self, operation, marker, *, dispatch_authorized):
        require(dispatch_authorized and re.fullmatch("octalve-nonpayment-[a-f0-9]{32}", marker))
        self.reason = marker
        self.api.power(self.p["instance"], operation)


def current_notice(message):
    match = re.fullmatch(r"vps_ready:v1:([1-9][0-9]{0,18})", message.idempotency_key)
    if not match:
        return False
    try:
        service = Service.objects.get(pk=int(match[1]), status="active", client__email=message.recipient,
            client__is_active=True, invoice__status="paid", invoice__amount_due=0, order__status="provisioned")
        binding(service)
        return (service.invoice.client_id == service.client_id == service.order.client_id
                and service.invoice.order_id == service.order_id and not Transaction.objects.filter(
                    invoice_id=service.invoice_id, metadata__financial_exception_review_required=True).exists())
    except FAILURES:
        return False
