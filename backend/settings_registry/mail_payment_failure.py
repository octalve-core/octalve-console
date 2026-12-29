"""Bounded independent live Paystack decline notices, without ledger mutation."""
from datetime import timedelta
from decimal import Decimal
from django.db import transaction, DatabaseError
from django.db.models import Exists, OuterRef, CharField
from django.db.models.functions import Cast
from django.utils import timezone
from audit.models import AuditLog
from payments.models import PaymentIntent, PaymentGateway, Transaction
from payments.live_binding import resolve_live_key
from payments.financial_exceptions import _read, numeric_id, ExceptionRefused
from payments.readback import REFERENCE
from billing.models import Invoice
from .models import EmailTemplate
from .mail_authority import _transactional_event, invoice_values
from .mail_events import invoice_current

def eligible(intent):
    inv=intent.invoice
    return bool(intent.status in ("pending","processing","expired","failed") and intent.is_expired()
        and isinstance(intent.metadata,dict) and intent.metadata.get("payment_mode")=="live"
        and intent.metadata.get("gateway_binding")==intent.gateway.config
        and intent.gateway.code=="paystack" and not intent.gateway.test_mode and intent.gateway.status=="active"
        and REFERENCE.fullmatch(intent.reference) and invoice_current(inv,intent.client.email)
        and inv.client_id==intent.client_id and inv.amount_paid==0 and inv.amount_due==inv.total==intent.amount
        and inv.currency==intent.currency and inv.order.status=="pending_payment"
        and not Transaction.objects.filter(invoice=inv,status="successful",transaction_type="payment").exists())

def current(message):
    import re
    match=re.fullmatch(r"payment:([1-9][0-9]{0,18}):failed",message.idempotency_key)
    if not match:return False
    intent=PaymentIntent.objects.select_related("invoice__order","invoice__client","client","gateway").filter(pk=int(match[1])).first()
    return bool(intent and intent.client.email==message.recipient and eligible(intent)
        and AuditLog.objects.filter(action="payment_failure_readback",entity_type="PaymentIntent",entity_id=str(intent.pk),
             details__state="failed",details__reference=intent.reference,details__currency=intent.currency).exists())

def inspect(pk):
    intent=PaymentIntent.objects.select_related("invoice__order","invoice__client","client","gateway").get(pk=pk)
    if not eligible(intent):return False
    result=_read("transaction/verify/"+intent.reference,resolve_live_key(intent.gateway))
    if not isinstance(result,dict) or result.get("domain")!="live" or result.get("reference")!=intent.reference:
        return False
    if type(result.get("amount")) is not int or Decimal(result["amount"])/100!=intent.amount or result.get("currency")!=intent.currency:
        return False
    remote=numeric_id(result.get("id"))
    observed=result.get("status")
    with transaction.atomic():
        locked=PaymentIntent.objects.select_for_update().get(pk=pk)
        invoice=Invoice.objects.select_for_update().get(pk=locked.invoice_id)
        gateway=PaymentGateway.objects.select_for_update().get(pk=locked.gateway_id)
        locked.invoice=invoice;locked.gateway=gateway
        if not eligible(locked) or locked.metadata!=intent.metadata or gateway.config!=intent.gateway.config:
            return False
        AuditLog.objects.create(actor=None,action="payment_failure_readback",entity_type="PaymentIntent",entity_id=str(pk),
            entity_name="Payment status readback",details={"state":"failed" if observed=="failed" else "not_failed",
                "reference":locked.reference,"currency":locked.currency,"remote_id":remote})
        if observed!="failed":return False
        return _transactional_event(f"payment:{pk}:failed","payment_failed",invoice.client,
            {"invoice.number":str(invoice.invoice_number),"invoice.due_date":timezone.localtime(invoice.due_date).strftime("%d %b %Y"),
             **invoice_values(invoice)})

def run_due(limit=1):
    if not EmailTemplate.objects.filter(key="payment_failed",is_active=True).exists():return 0
    from payments.live_reconciliation import enabled
    if not enabled():return 0
    now=timezone.now()
    previous=AuditLog.objects.filter(action__in=("payment_failure_readback","payment_failure_readback_deferred"),entity_type="PaymentIntent",
            entity_id=Cast(OuterRef("pk"),CharField()),created_at__gte=now-timedelta(hours=6))
    rows=PaymentIntent.objects.filter(status__in=("pending","processing","expired","failed"),expires_at__lte=now,
        created_at__gte=now-timedelta(days=2),metadata__payment_mode="live",gateway__code="paystack",
        gateway__test_mode=False,gateway__status="active",invoice__status__in=("unpaid","overdue"),
        client__email_verified_at__isnull=False,client__is_active=True).annotate(checked=Exists(previous)).filter(checked=False)
    count=0
    for pk in list(rows.order_by("expires_at","pk").values_list("pk",flat=True)[:min(max(int(limit),1),2)]):
        try:count+=int(inspect(pk))
        except (ExceptionRefused,PaymentIntent.DoesNotExist,PaymentGateway.DoesNotExist,Invoice.DoesNotExist,ValueError,KeyError,TypeError):
            AuditLog.objects.create(actor=None,action="payment_failure_readback_deferred",entity_type="PaymentIntent",
                entity_id=str(pk),entity_name="Payment status check deferred",details={})
        except DatabaseError:
            continue
    return count
