"""Read-only refund and dispute evidence. No debit or case decisions."""
from datetime import timedelta
import re
from django.db import transaction, DatabaseError
from django.db.models import Q, F
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from audit.models import AuditLog
from .alternative_transport import MONNIFY_HOST, monnify_body, monnify_token, packet, remote_id_valid
from .financial_exceptions import ExceptionRefused, numeric_id, store_notice
from .live_binding import resolve_credentials, resolve_live_key
from .models import Transaction, PaymentGateway
from .readback import _money
from .refund_authority import record_processed, verified_collection

MONNIFY_EVENTS = {"SUCCESSFUL_REFUND": "COMPLETED", "FAILED_REFUND": "FAILED"}
# Flutterwave v3 "completed" alone means initiated. Offline cases require evidence.
FINAL = {"completed-mpgs", "completedmpgs", "completed-bank-transfer", "completed-momo", "completed-preauth"}
CASES = "flutterwave_cases_v1"
NEXT = "flutterwave_scan_after_v1"


def require(ok):
    if not ok:
        raise ExceptionRefused("Financial evidence is incomplete.")


def _minor(value):
    amount = _money(value)
    require(amount < 10**12)
    return int(amount * 100)


def _monnify_proof(event, body):
    remote, case = body["transactionReference"], body["refundReference"]
    require(remote_id_valid("monnify", remote) and isinstance(case, str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", case)
            and body["refundStatus"] == MONNIFY_EVENTS[event]
            and body.get("currencyCode", "NGN") == "NGN" and body.get("currency", "NGN") == "NGN")
    return {"transaction_id": remote, "case_id": case, "amount_minor": _minor(body["refundAmount"]),
            "currency": "NGN", "kind": "refund",
            "state": "processed" if body["refundStatus"] == "COMPLETED" else "failed"}


def monnify_notice(gateway, event, body):
    # Called only by the signature-verified webhook inbox.
    require(gateway.code == "monnify" and not gateway.test_mode and resolve_live_key(gateway))
    return store_notice(gateway, event, {"mode": "live", "binding": gateway.config,
                                          **_monnify_proof(event, body)})


@sensitive_variables()
def read_monnify_refund(event):
    creds = resolve_credentials(event.gateway)
    require(creds and event.gateway.code == "monnify")
    case = event.payload["case_id"]
    require(isinstance(case, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", case))
    body = monnify_body(packet("GET", MONNIFY_HOST + "/api/v1/refunds/" + case,
                        headers={"Authorization": "Bearer " + monnify_token(creds[1])}))
    proof = _monnify_proof(event.event_type, body)
    require(all(event.payload.get(k) == v for k, v in proof.items()))
    return proof


@sensitive_variables()
def _get(path, key, params=None):
    response = packet("GET", "https://api.flutterwave.com/v3/" + path,
                      headers={"Authorization": "Bearer " + key}, params=params, max_bytes=524288)
    require(response["status"] == "success")
    return response


def _case(t, kind, data, flw_ref):
    refund = kind == "refund"
    amount = _minor(data["amount_refunded" if refund else "amount"])
    require(numeric_id(data["transaction_id"]) == t.provider_reference
            and data["flw_ref"] == flw_ref and data.get("tx_ref", t.reference) == t.reference
            and data.get("currency", t.currency) == t.currency and amount <= int(t.amount * 100))
    state = data["status"]
    require(isinstance(state, str) and re.fullmatch("[a-zA-Z0-9_-]{1,48}", state))
    state = state.lower()
    if refund:
        state = "processed" if state in FINAL else "failed" if state == "failed" else "pending"
    return {"case_id": numeric_id(data["id"]), "kind": kind, "transaction_id": t.provider_reference,
            "state": state, "currency": t.currency, "amount_minor": amount}


@sensitive_variables()
def flutterwave_evidence(t, key):
    require(key and t.gateway.code == "flutterwave" and verified_collection(t, t.gateway))
    remote = numeric_id(t.provider_reference)
    charge = _get(f"transactions/{remote}/verify", key)["data"]
    flw_ref = charge["flw_ref"]
    require(numeric_id(charge["id"]) == remote and charge["tx_ref"] == t.reference
            and charge["currency"] == t.currency and _money(charge["amount"]) == t.amount
            and isinstance(flw_ref, str) and 0 < len(flw_ref) <= 200)
    cases = {}
    for kind, path in (("refund", "refunds"), ("dispute", "chargebacks")):
        for page in range(1, 6):
            response = _get(path, key, {"flw_ref": flw_ref, "page": page})
            rows = response["data"]
            info = response["meta"]["page_info"]
            require(isinstance(rows, list) and len(rows) <= 100 and int(info["current_page"]) == page
                    and 0 <= int(info["total_pages"]) <= 5)
            for row in rows:
                proof = _case(t, kind, row, flw_ref)
                name = kind + "_" + proof["case_id"]
                require(name not in cases and len(cases) < 100)
                cases[name] = proof
            if page >= int(info["total_pages"]):
                require(sum(c["kind"] == kind for c in cases.values()) == int(info["total"]))
                break
    return cases


def apply_flutterwave(t, observations):
    with transaction.atomic():
        g = PaymentGateway.objects.select_for_update().get(pk=t.gateway_id)
        current = Transaction.objects.select_for_update().get(pk=t.pk)
        require(g.code == "flutterwave" and g.config == t.gateway.config and resolve_live_key(g)
                and verified_collection(current, g) and current.reference == t.reference
                and current.provider_reference == t.provider_reference and current.amount == t.amount)
        old = current.metadata.get(CASES, {})
        require(old == t.metadata.get(CASES, {}) and len(set(old).union(observations)) <= 100)
        for name, proof in observations.items():
            if old.get(name) == proof:
                continue
            prior = old.get(name)
            if prior:
                require(all(prior[k] == proof[k] for k in proof if k != "state")
                        and not (prior["kind"] == "refund" and prior["state"] == "processed"))
            if proof["kind"] == "refund" and proof["state"] == "processed":
                record_processed(current, proof)
            current.metadata["financial_exception_review_required"] = True
            if current.metadata.get("financial_exception_closure_v1"):
                current.metadata["financial_exception_closure_v1"]["reopened"] = True
            AuditLog.objects.create(actor=None, action="payment_exception_verified", entity_type="Transaction",
                entity_id=str(current.pk), entity_name="Flutterwave financial exception",
                details={**proof, "invoice_id": current.invoice_id, "review_required": True})
        # Never erase history if a provider's time window moves.
        current.metadata[CASES] = {**old, **observations}
        current.metadata[NEXT] = (timezone.now() + timedelta(hours=12)).isoformat()
        current.save(update_fields=["metadata"])


def scan_flutterwave():
    """One live payment per pass. Poll only the v3 merchant API, never fabricate webhook events."""
    now = timezone.now()
    t = Transaction.objects.select_related("gateway").filter(status="successful", transaction_type="payment",
        gateway__code="flutterwave", gateway__test_mode=False, gateway__status="active", webhook_verified=True,
        metadata__payment_mode="live", metadata__provider_api_verified=True).filter(
        Q(metadata__flutterwave_scan_after_v1__isnull=True) | Q(metadata__flutterwave_scan_after_v1__lte=now.isoformat())
        ).order_by(F("metadata__flutterwave_scan_after_v1").asc(nulls_first=True), "pk").first()
    if not t:
        return "idle"
    try:
        apply_flutterwave(t, flutterwave_evidence(t, resolve_live_key(t.gateway)))
        return "processed"
    except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError, OSError, DatabaseError,
            Transaction.DoesNotExist, PaymentGateway.DoesNotExist):
        with transaction.atomic():
            current = Transaction.objects.select_for_update().filter(pk=t.pk).first()
            if current and current.metadata.get(NEXT) == t.metadata.get(NEXT):
                current.metadata[NEXT] = (now + timedelta(minutes=30)).isoformat()
                current.save(update_fields=["metadata"])
        return "held"


def close_alternative(user, original, password, totp):
    """Re-read cases before closing accounting. Never resume fulfillment after a loss."""
    from providers.connection_stepup import check_mutation
    from .models import WebhookEvent
    from .refund_authority import refund_rows
    g = original.gateway
    require(verified_collection(original, g) and original.metadata.get("financial_exception_review_required") is True)
    check_mutation(user, password, totp)
    key = resolve_live_key(g)
    require(key)
    if g.code == "monnify":
        events = WebhookEvent.objects.filter(gateway=g, is_verified=True, event_type__in=MONNIFY_EVENTS,
            payload__transaction_id=original.provider_reference, payload__mode="live").order_by("pk")
        receipts = list(events.select_related("gateway")[:11])
        require(0 < len(receipts) <= 10)
        proofs = []
        for event in receipts:
            require(event.is_processed and event.payload["binding"] == g.config)
            proof = read_monnify_refund(event)
            require(event.payload["verified_case"] == proof)
            proofs.append(proof)
    else:
        cases = flutterwave_evidence(original, key)
        require(cases and cases == original.metadata.get(CASES))
        proofs = list(cases.values())
    refunds, disputes, liability = {}, [], 0
    for proof in proofs:
        if proof["kind"] == "refund":
            require(proof["state"] in ("failed", "processed"))
            if proof["state"] == "processed":
                refunds[proof["case_id"]] = proof["amount_minor"]
        else:
            require(proof["state"] in ("won", "lost", "accepted"))
            if proof["state"] != "won":
                liability += proof["amount_minor"]
            disputes.append(proof)
    require(liability <= int(original.amount * 100))
    with transaction.atomic():
        gateway = PaymentGateway.objects.select_for_update().get(pk=g.pk)
        t = Transaction.objects.select_for_update().get(pk=original.pk)
        require(gateway.config == g.config and gateway.code == g.code and resolve_live_key(gateway)
                and t.metadata == original.metadata and verified_collection(t, gateway)
                and t.reference == original.reference and t.provider_reference == original.provider_reference)
        if g.code == "monnify":
            require(list(events.values_list("pk", "is_processed", "payload")[:11]) ==
                    [(e.pk, e.is_processed, e.payload) for e in receipts])
        require({r.metadata["provider_refund_id"]: int(r.amount * 100) for r in refund_rows(t)} == refunds)
        hold = bool(refunds or liability)
        receipt = {"closed_at": timezone.now().isoformat(), "refund_cases": len(refunds),
                   "dispute_cases": len(disputes), "dispute_liability_minor": liability, "disputes": disputes,
                   "fulfillment_hold_retained": hold, "cash_settlement_verified": False}
        t.metadata.update(financial_exception_closure_v1=receipt, financial_exception_review_required=hold)
        t.save(update_fields=["metadata", "updated_at"])
        AuditLog.objects.create(actor=user, action="payment_exception_closed", entity_type="Transaction",
            entity_id=str(t.pk), entity_name=f"{g.code} financial exception", details=receipt)
        return {"state": "closed", "fulfillment_hold_retained": hold}
