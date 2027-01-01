"""Event-specific queue producers and pre-send authority. Never send directly."""
from django.core import signing
from django.utils import timezone
from datetime import timedelta
from .mail_authority import _transactional_event, invoice_values

KEYS=("welcome","order_received","domain_active","domain_transfer_complete","domain_renewed",
      "support_ticket_created","support_ticket","invoice_overdue","domain_expiry_month","domain_expiry_week","refund","domain_expired","security_alert","domain_transfer_pending","payment_failed","service_delayed")
def reminder_allowed(user,key):
    from notifications.customer_views import _state
    pref={"invoice_due":"invoice_email_reminders","invoice_overdue":"invoice_email_reminders",
          "domain_expiry_month":"domain_email_reminders","domain_expiry_week":"domain_email_reminders"}.get(key)
    return not pref or _state(user)["preferences"][pref]

def _client(user):
    return user.is_active and user.role=="client" and user.email_verified_at is not None

def queue_welcome(user):
    return _transactional_event(f"customer:{user.pk}:welcome","welcome",user,{})

def queue_order(order):
    if order.source not in ("web","api") or order.status!="pending_payment":
        return False
    return _transactional_event(f"order:{order.pk}:received","order_received",order.client,
                                {"order.number":str(order.order_number)})

def domain_context(domain):
    return {"domain.name":domain.domain_name,
            "domain.renewal_date":timezone.localtime(domain.expiry_date).strftime("%d %b %Y")}

def queue_domain(domain,renewal_invoice=None):
    if not domain.is_active or domain.status!="active" or not domain.expiry_date:
        return False
    if renewal_invoice is not None:
        key="domain_renewed"
        event=f"domain:{domain.pk}:renewed:{renewal_invoice.pk}"
    else:
        key="domain_transfer_complete" if domain.registration_type=="transfer" else "domain_active"
        event=f"domain:{domain.pk}:{key}"
    return _transactional_event(event,key,domain.client,domain_context(domain))

def queue_security_change(user,kind):
    import uuid
    from audit.models import AuditLog
    from django.db import transaction, DatabaseError
    if not user.is_active or not user.email_verified_at or kind not in ("password","username"):
        return False
    try:
        with transaction.atomic():
            event=uuid.uuid4().hex
            AuditLog.objects.create(actor=user,action="account_security_notice",entity_type="User",
                 entity_id=str(user.pk),entity_name="Account security change",details={"event":event,"kind":kind})
            return _transactional_event(f"security:{user.pk}:{event}","security_alert",user,{})
    except DatabaseError:
        return False

def queue_transfer_pending(domain):
    return _transactional_event(f"domain:{domain.pk}:transfer_pending","domain_transfer_pending",domain.client,
                                {"domain.name":domain.domain_name})

def queue_refund(row):
    return _transactional_event(f"refund:{row.pk}:confirmed","refund",row.client,
        {"refund.amount":f"{row.currency} {row.amount:,.2f}","refund.reference":row.reference})

def queue_domain_expired(domain):
    if domain.status!="expired" or not domain.expiry_date:
        return False
    return _transactional_event(f"domain:{domain.pk}:expired:{int(domain.expiry_date.timestamp())}",
                                "domain_expired",domain.client,domain_context(domain))

def queue_ticket(ticket,message=None):
    if message is not None and (message.is_internal or message.sender_role not in ("admin","staff")):
        return False
    key="support_ticket" if message is not None else "support_ticket_created"
    event=f"ticket:{ticket.pk}:reply:{message.pk}" if message is not None else f"ticket:{ticket.pk}:created"
    return _transactional_event(event,key,ticket.client,{"ticket.number":str(ticket.ticket_number)})

def invoice_current(invoice, recipient):
    # Publicly created commercial invoices only (not legacy manual/test invoices).
    if not invoice or not invoice.order_id or not _client(invoice.client) or invoice.client.email!=recipient:
        return False
    order=invoice.order
    if (order.client_id!=invoice.client_id or order.source not in ("web","api","renewal")
            or order.status not in ("pending_payment","paid","ready_for_provisioning","provisioning","provisioned")
            or invoice.status not in ("unpaid","partially_paid","overdue","paid")
            or invoice.total<=0 or invoice.total!=order.total or invoice.currency!=order.currency):
        return False
    if not isinstance(invoice.metadata,dict) or not isinstance(order.metadata,dict):
        return False
    # Accept only server-issued billing snapshot with no sandbox/test markers.
    if (not isinstance(invoice.metadata.get("invoice_policy"),dict)
            or not isinstance(invoice.metadata.get("billing_contact"),dict)):
        return False
    return not any("sandbox" in key.lower() or "test" in key.lower() or "simulation" in key.lower()
                   for key in (*invoice.metadata,*order.metadata))

def current(message):
    import re
    from django.contrib.auth import get_user_model
    from billing.models import Invoice
    from domains.models import Domain
    from support.models import SupportTicket,TicketMessage
    from audit.models import AuditLog
    key=message.template.key
    event=message.idempotency_key
    if key=="payment_failed":
        from .mail_payment_failure import current as failure_current
        return failure_current(message)
    if key=="service_delayed":
        match=re.fullmatch(r"order:([1-9][0-9]{0,18}):service_delayed",event)
        if not match:return False
        invoice=Invoice.objects.select_related("client","order").filter(order_id=int(match[1])).first()
        return bool(invoice and invoice_current(invoice,message.recipient) and delayed_order(invoice))
    if key=="security_alert":
        match=re.fullmatch(r"security:([1-9][0-9]{0,18}):([0-9a-f]{32})",event)
        if not match:return False
        user=get_user_model().objects.filter(pk=int(match[1]),is_active=True,email_verified_at__isnull=False).first()
        return bool(user and user.email==message.recipient and AuditLog.objects.filter(
            actor=user,action="account_security_notice",entity_type="User",entity_id=str(user.pk),
            details__event=match[2],details__kind__in=("password","username")).exists())
    if key=="domain_transfer_pending":
        match=re.fullmatch(r"domain:([1-9][0-9]{0,18}):transfer_pending",event)
        if not match:return False
        domain=Domain.objects.select_related("client","order_item").filter(pk=int(match[1]),management_kind="registrar",registration_type="transfer",status__in=("pending","transfer_pending")).first()
        if not domain or not _client(domain.client) or domain.client.email!=message.recipient:return False
        try:
            from domains.live_registration import KEY,SALT
            entry=domain.metadata[KEY];grant=signing.loads(entry["grant"],salt=SALT)
            return bool(entry["state"]=="uncertain" and entry["rc_stage"]=="registration_reserved"
                    and entry.get("transfer_request_id") and grant["operation"]=="transfer" and grant["owner"]==domain.client_id
                    and grant["item"]==domain.order_item_id and grant["order"]==domain.order_item.order_id and grant["domain"]==domain.domain_name
                    and AuditLog.objects.filter(action="resellerclub_registration_stage",entity_type="Domain",entity_id=str(domain.pk),
                        details__order=grant["order"],details__transfer_request_id=entry["transfer_request_id"]).exists())
        except (KeyError,ValueError,TypeError,AttributeError,signing.BadSignature):return False
    if key=="refund":
        from payments.models import Transaction
        from payments.refund_authority import verified_collection
        match=re.fullmatch(r"refund:([1-9][0-9]{0,18}):confirmed",event)
        if not match:return False
        row=Transaction.objects.select_related("client","gateway").filter(pk=int(match[1]),transaction_type="refund",status="successful").first()
        if not row or not _client(row.client) or row.client.email!=message.recipient or not row.gateway or row.gateway.test_mode:return False
        meta=row.metadata
        if not isinstance(meta,dict) or meta.get("provider_api_verified") is not True:return False
        original=Transaction.objects.filter(pk=meta.get("original_payment_id"),client_id=row.client_id,invoice_id=row.invoice_id,gateway_id=row.gateway_id).first()
        return bool(original and verified_collection(original,row.gateway) and AuditLog.objects.filter(
            action="refund_ledger_recorded",entity_type="Transaction",entity_id=str(row.pk),
            details__refund_id=meta.get("provider_refund_id"),details__currency=row.currency).exists())
    if key=="domain_expired":
        match=re.fullmatch(r"domain:([1-9][0-9]{0,18}):expired:([0-9]{1,12})",event)
        if not match:return False
        domain=Domain.objects.select_related("client","order_item").filter(pk=int(match[1]),management_kind="registrar",status="expired",is_active=False,expiry_date__lte=timezone.now()).first()
        if not domain or not _client(domain.client) or domain.client.email!=message.recipient or not domain.provider_domain_id or int(domain.expiry_date.timestamp())!=int(match[2]):return False
        try:
            from domains.live_registration import KEY,SALT
            entry=domain.metadata[KEY];grant=signing.loads(entry["grant"],salt=SALT)
            return bool(entry["state"]=="confirmed" and grant["owner"]==domain.client_id and
                    grant["domain"]==domain.domain_name and grant["item"]==domain.order_item_id and
                    grant["order"]==domain.order_item.order_id and AuditLog.objects.filter(
                    action="domain_expiry_verified",entity_type="Domain",entity_id=str(domain.pk),
                    details__expiry=int(match[2])).exists())
        except (KeyError,ValueError,TypeError,AttributeError,signing.BadSignature):return False
    if key=="welcome":
        match=re.fullmatch(r"customer:([1-9][0-9]{0,18}):welcome",event)
        if not match:return False
        user=get_user_model().objects.filter(pk=int(match[1])).first()
        # Welcome is eligible for a new active address even before verification.
        return bool(user and user.is_active and user.role=="client" and user.email==message.recipient
                    and user.date_joined<=message.created_at)
    if key=="order_received":
        match=re.fullmatch(r"order:([1-9][0-9]{0,18}):received",event)
        if not match:return False
        invoice=Invoice.objects.select_related("client","order").filter(order_id=int(match[1])).first()
        return bool(invoice_current(invoice,message.recipient) and invoice.order.source in ("web","api"))
    if key in ("invoice_due","invoice_overdue"):
        match=re.fullmatch(r"invoice:([1-9][0-9]{0,18}):(due|overdue)",event)
        if not match or match[2]!=("due" if key=="invoice_due" else "overdue"):return False
        invoice=Invoice.objects.select_related("client","order").filter(pk=int(match[1])).first()
        if not invoice_current(invoice,message.recipient) or not reminder_allowed(invoice.client,key) or invoice.status not in ("unpaid","partially_paid","overdue") or invoice.amount_due<=0:return False
        return (timezone.now()<invoice.due_date<=timezone.now()+timedelta(days=7) if key=="invoice_due"
                else timezone.now()-timedelta(days=7)<=invoice.due_date<=timezone.now())
    if key in ("domain_expiry_month","domain_expiry_week"):
        match=re.fullmatch(r"domain:([1-9][0-9]{0,18}):(month|week):([0-9]{1,12})",event)
        if not match or match[2]!=("month" if key=="domain_expiry_month" else "week"):return False
        domain=Domain.objects.select_related("client","order_item").filter(pk=int(match[1]),management_kind="registrar",
                    status="active",is_active=True,expiry_date__gt=timezone.now()).first()
        if not domain or not _client(domain.client) or domain.client.email!=message.recipient or not domain.provider_domain_id:return False
        if not reminder_allowed(domain.client,key) or int(domain.expiry_date.timestamp())!=int(match[3]):return False
        days=(domain.expiry_date-timezone.now()).total_seconds()/86400
        if not ((7<days<=30) if key=="domain_expiry_month" else (0<days<=7)):return False
        try:
            from domains.live_registration import KEY,SALT
            entry=domain.metadata[KEY]
            grant=signing.loads(entry["grant"],salt=SALT)
            return bool(entry["state"]=="confirmed" and grant["owner"]==domain.client_id and
                        grant["domain"]==domain.domain_name and grant["item"]==domain.order_item_id and
                        grant["order"]==domain.order_item.order_id and AuditLog.objects.filter(
                        action="live_domain_registration_confirmed",entity_type="Domain",entity_id=str(domain.pk)).exists())
        except (KeyError,ValueError,TypeError,AttributeError,signing.BadSignature):return False
    if key in ("domain_active","domain_transfer_complete","domain_renewed"):
        match=re.fullmatch(r"domain:([1-9][0-9]{0,18}):(domain_active|domain_transfer_complete|renewed)(?::([1-9][0-9]{0,18}))?",event)
        if not match:return False
        domain=Domain.objects.select_related("client","order_item").filter(pk=int(match[1]),management_kind="registrar",
            status="active",is_active=True,expiry_date__gt=timezone.now()).first()
        if not domain or not _client(domain.client) or domain.client.email!=message.recipient or not domain.provider_domain_id:
            return False
        try:
            from domains.live_registration import KEY,SALT
            entry=domain.metadata[KEY]
            grant=signing.loads(entry["grant"],salt=SALT)
            if (entry["state"]!="confirmed" or grant["owner"]!=domain.client_id or grant["domain"]!=domain.domain_name
                    or grant["item"]!=domain.order_item_id or grant["order"]!=domain.order_item.order_id):
                return False
            if key=="domain_renewed":
                if match[2]!="renewed" or not match[3]:return False
                from domains.resellerclub_renewals import RENEW
                renew=domain.metadata[RENEW]
                return bool(renew["state"]=="confirmed" and renew["invoice"]==int(match[3]) and
                    AuditLog.objects.filter(action="domain_renewal_confirmed",entity_type="Domain",entity_id=str(domain.pk),
                                            details__invoice=int(match[3])).exists())
            return (match[2]==key and not match[3] and
                    domain.registration_type==("transfer" if key=="domain_transfer_complete" else "register") and
                    AuditLog.objects.filter(action="live_domain_registration_confirmed",entity_type="Domain",
                                            entity_id=str(domain.pk)).exists())
        except (KeyError,ValueError,TypeError,AttributeError,signing.BadSignature):
            return False
    if key in ("support_ticket","support_ticket_created"):
        match=re.fullmatch(r"ticket:([1-9][0-9]{0,18}):(created|reply)(?::([1-9][0-9]{0,18}))?",event)
        if not match:return False
        ticket=SupportTicket.objects.select_related("client").filter(pk=int(match[1])).exclude(status="trash").first()
        if not ticket or not _client(ticket.client) or ticket.client.email!=message.recipient:return False
        if key=="support_ticket_created":return match[2]=="created" and not match[3]
        return bool(match[2]=="reply" and match[3] and TicketMessage.objects.filter(
            pk=int(match[3]),ticket=ticket,is_internal=False,sender_role__in=("staff","admin")).exists())
    return False

def delayed_order(invoice):
    from provisioning.models import ProvisioningTask
    from provisioning.authority import evaluate_payment_to_provisioning
    from payments.models import Transaction
    if invoice.status!="paid" or invoice.order.status!="paid":return False
    payments=list(Transaction.objects.select_related("gateway").filter(invoice=invoice,status="successful",transaction_type="payment")[:2])
    if len(payments)!=1 or not evaluate_payment_to_provisioning(invoice,payments[0]).approved:return False
    return ProvisioningTask.objects.filter(order_id=invoice.order_id,service__client_id=invoice.client_id,
        service__invoice_id=invoice.pk,service__status__in=("pending","provisioning"),action="provision",
        status="pending_confirmation",metadata__authority="verified_paid_order",metadata__remote_create__state="dispatched_uncertain",
        created_at__lte=timezone.now()-timedelta(hours=1)).exists()

def queue_delayed(limit=5):
    from billing.models import Invoice
    from provisioning.models import ProvisioningTask
    from django.db.models import Exists,OuterRef,Value,CharField
    from django.db.models.functions import Concat,Cast
    from .models import EmailTemplate,ConsoleMailOutbox
    if not EmailTemplate.objects.filter(key="service_delayed",is_active=True).exists():return 0
    pending=ProvisioningTask.objects.filter(order_id=OuterRef("order_id"),action="provision",status="pending_confirmation",
        metadata__authority="verified_paid_order",metadata__remote_create__state="dispatched_uncertain",created_at__lte=timezone.now()-timedelta(hours=1))
    already=ConsoleMailOutbox.objects.filter(idempotency_key=Concat(Value("order:"),Cast(OuterRef("order_id"),CharField()),Value(":service_delayed")))
    rows=Invoice.objects.select_related("client","order").filter(status="paid",order__status="paid",client__email_verified_at__isnull=False,client__is_active=True).annotate(pending=Exists(pending),already=Exists(already)).filter(pending=True,already=False)
    count=0
    for inv in rows.order_by("pk")[:limit]:
        if invoice_current(inv,inv.client.email) and delayed_order(inv):
            count+=int(_transactional_event(f"order:{inv.order_id}:service_delayed","service_delayed",inv.client,{"order.number":str(inv.order.order_number)}))
    return count

def queue_reminders(limit=10):
    """Bounded notices from persisted due dates, no purchase or financial mutation.

    Existing hosting renewal schedules retain their original reminder authority.
    Date-window and idempotency checks prevent duplicate notifications.
    """
    from billing.models import Invoice
    from domains.models import Domain
    from .models import EmailTemplate,ConsoleMailOutbox
    from django.db.models import Exists,OuterRef,Value,CharField
    from django.db.models.functions import Concat,Cast
    from types import SimpleNamespace
    now=timezone.now()
    active=set(EmailTemplate.objects.filter(key__in=("invoice_due","invoice_overdue","domain_expiry_month","domain_expiry_week"),is_active=True).values_list("key",flat=True))
    count=0
    for key,suffix,lo,hi in (("invoice_due","due",now,now+timedelta(days=7)),("invoice_overdue","overdue",now-timedelta(days=7),now)):
        if key not in active:continue
        existing=ConsoleMailOutbox.objects.filter(idempotency_key=Concat(Value("invoice:"),Cast(OuterRef("pk"),CharField()),Value(":"+suffix)))
        rows=Invoice.objects.select_related("client","order").filter(status__in=("unpaid","partially_paid","overdue"),amount_due__gt=0,order__isnull=False,
            client__is_active=True,client__email_verified_at__isnull=False,due_date__gt=lo,due_date__lte=hi).exclude(
            metadata__has_key="hosting_renewal_v1").annotate(notified=Exists(existing)).filter(notified=False).order_by("due_date","pk")[:limit]
        for invoice in rows:
            if not invoice_current(invoice,invoice.client.email) or not reminder_allowed(invoice.client,key):continue
            count+=int(_transactional_event(f"invoice:{invoice.pk}:{suffix}",key,invoice.client,{"invoice.number":invoice.invoice_number,
                      "invoice.due_date":timezone.localtime(invoice.due_date).strftime("%d %b %Y"),**invoice_values(invoice)}))
    # No large unbounded scan. Select the nearest qualifying expiry dates and
    # exclude already queued rows in the current notice window.
    for key,suffix,lo,hi in (("domain_expiry_month","month",now+timedelta(days=7),now+timedelta(days=30)),("domain_expiry_week","week",now,now+timedelta(days=7))):
        if key not in active:continue
        # Timestamp key computed in Python; bounded query uses anti-join on
        # per-period key prefix and the recent outbox window.
        # The final event uses the exact expiry timestamp for idempotency.
        existing=ConsoleMailOutbox.objects.filter(idempotency_key__startswith=Concat(Value("domain:"),Cast(OuterRef("pk"),CharField()),Value(":"+suffix+":")),created_at__gte=now-timedelta(days=31))
        rows=Domain.objects.select_related("client","order_item").filter(
            management_kind="registrar",status="active",is_active=True,expiry_date__gt=lo,expiry_date__lte=hi,
            client__is_active=True,client__email_verified_at__isnull=False,
            metadata__live_domain_registration_v1__state="confirmed").annotate(notified=Exists(existing)).filter(notified=False).order_by("expiry_date","pk")[:limit]
        for domain in rows:
            event=f"domain:{domain.pk}:{suffix}:{int(domain.expiry_date.timestamp())}"
            if ConsoleMailOutbox.objects.filter(idempotency_key=event).exists():continue
            message=SimpleNamespace(template=SimpleNamespace(key=key),idempotency_key=event,recipient=domain.client.email)
            if current(message):
                count+=int(_transactional_event(event,key,domain.client,domain_context(domain)))
            if count>=limit:break
    return count
