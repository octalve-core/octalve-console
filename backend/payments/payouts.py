"""Merchant payout evidence. Never initiates payment, disbursement or delivery."""
import hashlib
import re
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from audit.models import AuditLog
from .alternative_transport import packet, remote_id_valid
from .live_binding import resolve_live_key
from .models import Transaction, PaymentGateway, PaymentIntent, WebhookEvent
from .readback import _money, collection_fee, _read_gateway_payment
from .vault_binding import SOURCE_KEY

PENDING = ("awaiting_reconciliation", "fee_unknown")


def require(flag):
    if not flag:
        raise ValueError("Inconsistent payout evidence.")


@transaction.atomic
def signed_monnify(gateway, body):
    """Called only after authentication of the unmodified Monnify webhook body."""
    batch = body["settlementReference"]
    rows = body["transactions"]
    require(isinstance(batch, str) and re.fullmatch(r"[A-Za-z0-9_.|-]{1,120}", batch)
            and type(body["transactionsCount"]) is int and isinstance(rows, list)
            and 0 < len(rows) == body["transactionsCount"] <= 200 and resolve_live_key(gateway))
    # Persist no bank, customer, or card data. Every row still needs independent API evidence.
    seen = set()
    for row in rows:
        remote = row["transactionReference"]
        ref = row["paymentReference"]
        require(row["paymentStatus"] == "PAID" and row["currency"] == "NGN"
                and remote_id_valid("monnify", remote) and isinstance(ref, str) and 0 < len(ref) <= 200)
        require(remote not in seen)
        seen.add(remote)
        digest = hashlib.sha256(f"{gateway.pk}|{batch}|{remote}".encode()).hexdigest()
        payload = {"batch": batch, "remote": remote, "reference": ref, "binding": gateway.config,
                   "amount": format(_money(row["amountPaid"]), ".2f"), "currency": row["currency"]}
        saved, _ = WebhookEvent.objects.get_or_create(event_id="payout_" + digest, defaults={
            "gateway": gateway, "event_type": "SETTLEMENT", "is_verified": True, "headers": {},
            "payload": payload, "is_processed": True, "processed_at": timezone.now()})
        require(saved.payload == payload and saved.is_verified and saved.gateway_id == gateway.pk)


def match_line(t, rows, paystack):
    require(isinstance(rows, list))
    field = "reference" if paystack else "tx_ref"
    matches = [r for r in rows if r.get(field) == t.reference or str(r.get("id")) == t.provider_reference]
    if not matches:
        return None
    require(len(matches) == 1)
    row = matches[0]
    require(str(row["id"]) == t.provider_reference and row[field] == t.reference and row["currency"] == t.currency)
    if paystack:
        require(row["domain"] == "live" and row["status"] == "success" and type(row["amount"]) is int
                and row["amount"] == t.amount * 100)
        fee = collection_fee("paystack", t.amount, row)
    else:
        require(row["status"] == "successful" and _money(row["charged_amount"]) == t.amount
                and row.get("subaccount_settlement", 0) == 0)
        fee = collection_fee("flutterwave", t.amount, {"amount_settled": row["settlement_amount"]})
    require(fee is not None)
    return fee


@sensitive_variables()
def read(t, intent, secret):
    code = t.gateway.code
    if code == "monnify":
        proofs = list(WebhookEvent.objects.filter(gateway_id=t.gateway_id, is_verified=True, event_type="SETTLEMENT",
                    payload__remote=t.provider_reference, payload__binding=t.gateway.config).values_list("payload", flat=True)[:2])
        if not proofs:
            return None, {}
        require(len(proofs) == 1)
        proof = proofs[0]
        require(proof["reference"] == t.reference and _money(proof["amount"]) == t.amount and proof["currency"] == t.currency)
        payment = _read_gateway_payment(intent, secret)
        require(payment.remote_id == t.provider_reference and payment.fee is not None
                and payment.gateway == code and payment.reference == t.reference
                and payment.amount == t.amount and payment.currency == t.currency)
        return (proof["batch"], payment.fee), {}
    require(code in ("paystack", "flutterwave"))
    ps = code == "paystack"
    root = "https://api.paystack.co/settlement" if ps else "https://api.flutterwave.com/v3/settlements"
    headers = {"Authorization": "Bearer " + secret}
    cursor = t.metadata.get("payout_cursor", {})
    page, offset, sub = (int(cursor.get(k, default)) for k, default in (("page", 1), ("offset", 0), ("sub", 1)))
    require(1 <= page <= 500 and 0 <= offset < 500 and 1 <= sub <= 2000)
    start = t.paid_at.date() - timedelta(days=1)
    end = min(timezone.now().date()+timedelta(days=1), start+timedelta(days=31))
    query = {"from": start.isoformat(), "to": end.isoformat(), "page": page}
    if ps:
        query.update(status="success", perPage=20)
    listing = packet("GET", root, headers=headers, params=query, max_bytes=524288)
    require(listing["status"] is True if ps else listing["status"] == "success")
    batches = listing["data"]
    require(isinstance(batches, list))
    if offset >= len(batches):
        total = (listing.get("meta", {}).get("pageCount", 1) if ps
                 else listing.get("meta", {}).get("page_info", {}).get("total_pages", 1))
        return None, {"page": page+1} if page < int(total) else {}
    batch = batches[offset]
    after = {"page": page, "offset": offset+1}
    if batch["status"] != ("success" if ps else "completed") or batch["currency"] != t.currency:
        return None, after
    batch_id = str(batch["id"])
    require(re.fullmatch(r"[1-9][0-9]{0,19}", batch_id))
    if cursor.get("batch") != batch_id:
        sub = 1
    if ps:
        require(batch["domain"] == "live")
        data = packet("GET", root+"/"+batch_id+"/transactions", headers=headers, params={"page": sub, "perPage": 20},
                      max_bytes=524288)
        require(data["status"] is True)
        lines, pages = data["data"], data.get("meta", {}).get("pageCount", 1)
    else:
        data = packet("GET", root+"/"+batch_id, headers=headers, params={"page": sub}, max_bytes=524288)
        detail = data["data"]
        require(data["status"] == "success" and detail["status"] == "completed"
                and detail["currency"] == t.currency and str(detail["id"]) == batch_id)
        lines = detail["transactions"]
        pages = data.get("meta", {}).get("page_info", {}).get("total_pages", 1)
    fee = match_line(t, lines, ps)
    if fee is not None:
        return (batch_id, fee), {}
    if sub < int(pages):
        after = {"page": page, "offset": offset, "batch": batch_id, "sub": sub+1}
    return None, after


def eligible(qs):
    return qs.filter(status="successful", transaction_type="payment", webhook_verified=True,
        metadata__provider_api_verified=True, metadata__payment_mode="live", metadata__payout_state__in=PENDING,
        gateway__test_mode=False, gateway__status="active").filter(
            Q(metadata__financial_exception_review_required__isnull=True) | Q(metadata__financial_exception_review_required=False),
            paid_at__isnull=False)


def reconcile(t):
    # One read page per worker cycle. Recheck the transaction and merchant after all network I/O.
    require(t.metadata.get("verified_remote_id") == t.provider_reference and t.provider_reference)
    intent = PaymentIntent.objects.get(gateway_id=t.gateway_id, reference=t.reference, amount=t.amount, currency=t.currency,
        status="completed", invoice_id=t.invoice_id, client_id=t.client_id, metadata__payment_mode="live")
    require(intent.metadata["gateway_binding"][SOURCE_KEY] == t.gateway.config[SOURCE_KEY])
    secret = resolve_live_key(t.gateway)
    require(secret)
    match, cursor = read(t, intent, secret)
    with transaction.atomic():
        gateway = PaymentGateway.objects.select_for_update().get(pk=t.gateway_id)
        current = Transaction.objects.select_for_update().get(pk=t.pk)
        require(gateway.config == t.gateway.config and resolve_live_key(gateway) == secret
                and all(getattr(t,k) == getattr(current,k) for k in ("gateway_id","client_id","invoice_id","status",
                    "reference","provider_reference","amount","fee","net_amount","metadata","currency","webhook_verified")))
        fields = ["metadata", "updated_at"]
        current.metadata["payout_cursor"] = cursor
        current.metadata["payout_checked_at"] = timezone.now().isoformat()
        if match:
            batch, fee = match
            conflict = t.metadata.get("collection_fee_confirmed") is True and (t.fee != fee or t.net_amount != t.amount-fee)
            state = "fee_mismatch" if conflict else "provider_matched"
            current.metadata.update(payout_state=state, payout_reference=batch, payout_fee=str(fee))
            if not conflict:
                current.fee, current.net_amount = fee, t.amount-fee
                current.metadata["collection_fee_confirmed"] = True
                fields.extend(("fee","net_amount"))
            AuditLog.objects.create(actor=None, action="gateway_payout_review", entity_type="Transaction", entity_id=str(t.pk),
                entity_name=t.reference[:120], details={"provider":gateway.code, "state":state, "batch":batch, "fee":str(fee)})
        current.save(update_fields=fields)
        return current.metadata["payout_state"] == "provider_matched"


def run_due():
    candidates = eligible(Transaction.objects.select_related("gateway")).filter(
        updated_at__lt=timezone.now()-timedelta(minutes=15)).order_by("updated_at","pk")[:1]
    for t in candidates:
        try:
            return int(reconcile(t))
        except (ValueError, TypeError, KeyError, ArithmeticError, AttributeError, PaymentIntent.DoesNotExist,
                PaymentGateway.DoesNotExist, Transaction.DoesNotExist, OSError):
            Transaction.objects.filter(pk=t.pk,updated_at=t.updated_at).update(updated_at=timezone.now())
    return 0
