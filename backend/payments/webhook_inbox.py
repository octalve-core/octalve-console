"""Signed gateway notification inbox — an event is NOT settlement proof.

The public ingress remains disabled without explicit release approval. For
accepted signed events, only bounded redacted gateway reference metadata is
stored. No invoice/order, transaction or hosting service is changed here.
Independent API readback is mandatory for settlement.
"""
from decimal import Decimal
import hashlib
import json
import re
from django.conf import settings
from django.db import transaction as db_transaction
from .alternative_transport import EVENTS as COLLECTION_EVENTS, remote_id_valid
from payments.models import PaymentGateway, PaymentIntent, WebhookEvent
from payments.signatures import verify_webhook_signature
from payments.sandbox import gateway_can_read, secret_matches_mode

REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{3,119}$")


class WebhookRejected(ValueError):
    pass


def accept_signed_event(gateway_code, raw_body, headers):
    if not getattr(settings, "CLOUD_SIGNED_WEBHOOK_INGEST_ENABLED", False):
        raise WebhookRejected("Payment notification ingress is disabled.")
    if gateway_code not in COLLECTION_EVENTS:
        raise WebhookRejected("Unapproved webhook gateway.")
    if not isinstance(raw_body, bytes) or not 0 < len(raw_body) <= 65536:
        raise WebhookRejected("Malformed or oversized webhook.")
    gateway = PaymentGateway.objects.filter(code=gateway_code).first()
    if not gateway:
        raise WebhookRejected("Payment provider is unavailable.")
    secret = (gateway.get_secret_key() if gateway_code == "paystack"
              else gateway.get_webhook_secret())
    if not verify_webhook_signature(gateway_code, secret, headers, raw_body):
        raise WebhookRejected("Gateway signature could not be authenticated.")
    try:
        packet = json.loads(raw_body.decode("utf-8"), parse_float=Decimal)
    except (ValueError, UnicodeError) as exc:
        raise WebhookRejected("Webhook payload cannot be read.") from exc
    body_key="eventData" if gateway_code=="monnify" else "data"
    if not isinstance(packet, dict) or not isinstance(packet.get(body_key), dict):
        raise WebhookRejected("Webhook payload is invalid.")
    event = packet.get("eventType" if gateway_code=="monnify" else "event")
    from .financial_exceptions import EVENTS,record_signed,ExceptionRefused
    if gateway_code=="paystack" and isinstance(event,str) and event in EVENTS and not gateway.test_mode:
        try:
            return record_signed(gateway,event,packet["data"])
        except ExceptionRefused:
            raise WebhookRejected("Financial notification not accepted.") from None
    from .alternative_cases import MONNIFY_EVENTS, monnify_notice
    if gateway_code == "monnify" and isinstance(event, str) and event in MONNIFY_EVENTS and not gateway.test_mode:
        try:
            return monnify_notice(gateway, event, packet[body_key])
        except (ValueError, KeyError, TypeError, ArithmeticError):
            raise WebhookRejected("Refund notification not accepted.") from None
    if gateway_code == "monnify" and event == "SETTLEMENT" and not gateway.test_mode:
        from .payouts import signed_monnify
        try:
            signed_monnify(gateway, packet[body_key])
        except (ValueError, TypeError, KeyError, ArithmeticError):
            raise WebhookRejected("Settlement data could not be verified.") from None
        return None, False
    if event != COLLECTION_EVENTS[gateway_code]:
        return None, False
    body = packet[body_key]
    if gateway_code == "flutterwave" and body.get("status") != "successful":
        return None, False
    if gateway_code=="monnify" and body.get("paymentStatus")!="PAID":return None,False
    reference = body.get({"paystack":"reference","flutterwave":"tx_ref","monnify":"paymentReference"}[gateway_code])
    remote_id = body.get("transactionReference" if gateway_code=="monnify" else "id")
    if (not isinstance(reference, str) or not REF.fullmatch(reference)
            or not remote_id_valid(gateway_code,remote_id)):
        raise WebhookRejected("Webhook transaction identity invalid.")
    # Unknown/refunded/expired references should be investigated via the
    # gateway but MUST NOT create settlement, accounts or redirect authority.
    intent = PaymentIntent.objects.filter(reference=reference, gateway=gateway).first()
    if intent is None:
        return None, False
    if not gateway_can_read(gateway, intent.invoice):
        raise WebhookRejected("Payment provider is unavailable for this invoice.")
    # Live evidence is explicitly mode- and vault-binding-scoped. Preserve
    # historical test evidence shape and fingerprint.
    live = not gateway.test_mode
    if live and getattr(settings,"CLOUD_LIVE_PAYSTACK_RECONCILIATION_ENABLED",False):
        from .live_binding import resolve_live_key
        if ((gateway_code=="paystack" and body.get("domain")!="live") or not resolve_live_key(gateway)
                or intent.metadata.get("payment_mode")!="live" or intent.metadata.get("gateway_binding")!=gateway.config):
            raise WebhookRejected("Live notification authority is unavailable.")
    fingerprint = hashlib.sha256(
        f"{gateway.code}|{event}|{reference}|{remote_id}".encode("utf-8")).hexdigest()
    # Only minimal non-sensitive evidence is persisted. No raw payload/card,
    # customer email, cookie, auth header or full webhook headers are retained.
    with db_transaction.atomic():
        from billing.models import Invoice
        Invoice.objects.select_for_update().get(pk=intent.invoice_id)
        saved, created = WebhookEvent.objects.get_or_create(
            event_id="cloud_" + fingerprint,
            defaults={"gateway": gateway, "event_type": event,
                      "payload": {"intent_id": intent.pk, "reference": reference,
                                  "remote_id": str(remote_id), **({"mode":"live","binding":gateway.config} if live and getattr(settings,"CLOUD_LIVE_PAYSTACK_RECONCILIATION_ENABLED",False) else {})},
                      "headers": {}, "is_verified": True, "is_processed": False})
        if saved.gateway_id != gateway.pk or not saved.is_verified:
            raise WebhookRejected("Conflicting webhook event identity.")
        return saved, created
