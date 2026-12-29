"""Strict email personalization with no Jinja or user-controlled template evaluation."""
import re
from django.core.validators import validate_email
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from .models import EmailTemplate, ConsoleMailOutbox
from .communication_brand import CONSOLE, email_layout
from .mail_catalog import EVENTS, allowed_fields
from .mail_design import PRESETS, approved_default, effective_copy

TOKENS={
 "customer.first_name":"Customer","customer.full_name":"Customer Name",
 "invoice.number":"INV-2026-00001","invoice.due_date":"31 Oct 2026",
 "order.number":"ORD-2026-00001","domain.name":"example.com",
 "ticket.number":"TKT-1001","company.name":"Octalve Cloud","year":"2026",
 "service.label":"Starter Hosting","service.url":"https://console.example.test/client/services/1",
 "service.renewal_date":"31 Oct 2026",
 "domain.renewal_date":"31 Oct 2027", "invoice.amount_due":"NGN 20,000.00",
 "invoice.total":"NGN 20,000.00", "invoice.currency":"NGN",
 "refund.amount":"NGN 5,000.00","refund.reference":"REF-PREVIEW",
}
PATTERN=re.compile(r"{{\s*([a-z][a-z0-9_.]*)\s*}}")
ANY_TOKEN=re.compile(r"{{|}}")
def validate_content(subject,body,*,key=None,heading="",preheader="",cta_label=""):
    if not isinstance(subject,str) or not 3<=len(subject)<=200 or "\n" in subject or "\r" in subject:
        raise ValueError("Subject must be a single line, 3–200 characters.")
    if not isinstance(body,str) or not 1<=len(body)<=12000:
        raise ValueError("Message must contain 1–12000 characters.")
    for name,value,limit in (("Heading",heading,140),("Inbox preview",preheader,200),("Button label",cta_label,60)):
        if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 for c in value):
            raise ValueError(f"{name} must be a single line of at most {limit} characters.")
    allowed=allowed_fields(key) if key else None
    for text in (subject,body,heading,preheader,cta_label):
        tokens=set(PATTERN.findall(text))
        if tokens-set(TOKENS) or (allowed is not None and tokens-allowed):
            raise ValueError("An unsupported personalization field was used.")
        if ANY_TOKEN.search(PATTERN.sub("",text)):
            raise ValueError("Personalization tags must use {{customer.first_name}} syntax.")
    return subject,body

def presentation(template):
    event=EVENTS.get(template.key, (template.name,"","",False))
    design=approved_default(template)
    if design:
        return {"heading":design[1],"preheader":design[6],"cta_label":design[3]}
    data=template.metadata.get("presentation_v1",{}) if isinstance(template.metadata,dict) else {}
    if not isinstance(data,dict):
        data={}
    return {"heading":data.get("heading",event[0]),"preheader":data.get("preheader",""),
            "cta_label":data.get("cta_label",event[1])}

def render(template,context,*,sample=False,secure_url=""):
    fields=presentation(template)
    subject_copy,body_copy=effective_copy(template)
    validate_content(subject_copy,body_copy,key=template.key,**fields)
    if not isinstance(context,dict) or set(context)-set(TOKENS):
        raise ValueError("Unsupported message variables.")
    def replace(match):
        key=match.group(1)
        if key not in context or not isinstance(context[key],str) or len(context[key])>255:
            raise ValueError("A required message field is unavailable.")
        return context[key]
    def expand(value):
        return PATTERN.sub(replace,value)
    subject=expand(subject_copy)
    if "\r" in subject or "\n" in subject or len(subject)>255:
        raise ValueError("Message contains invalid header characters.")
    text=expand(body_copy)
    route=EVENTS.get(template.key, ("","","",False))[2]
    url=secure_url or (CONSOLE+route if route else "")
    if sample and template.key in ("verify_email","password_reset"):
        url=CONSOLE+"/client"
    if template.key in ("verify_email","password_reset") and url:
        instruction=("Confirm your email address using this link within 24 hours:" if template.key=="verify_email" else "To reset your password, open this link within one hour:")
        text += "\n\n"+instruction+"\n\nIf you did not request this, you can ignore this message."
    heading=expand(fields["heading"]) or subject
    preheader=expand(fields["preheader"])
    label=expand(fields["cta_label"])
    if template.key in ("verify_email","password_reset") and url:
        label=label or EVENTS[template.key][1]
    plain=text + ("\n\n"+label+": "+url if label and url else "") + "\n\nThe Octalve Cloud Team"
    design=PRESETS.get(template.key)
    rows=[]
    if design:
        for k,v in design[4]:
            if set(PATTERN.findall(v)) <= set(context):
                rows.append((k,expand(v)))
    if rows:
        plain += "\n\n" + "\n".join(f"{k}: {v}" for k,v in rows)
    return {"subject":subject,"body_text":plain,
            "body_html":email_layout(heading=heading,text=text,preheader=preheader,
                                      cta_label=label,cta_url=url,preview=sample,details=rows,tone=design[5] if design else "blue")}

def preview(template):
    # Only bounded synthetic fixtures, never an actual client's data.
    return render(template,TOKENS,sample=True)

@transaction.atomic
def queue_templated_message(*,event_key,template_key,recipient,context,marketing_consent=False):
    """Internal only. No public queue endpoint, no automatic delivery claim."""
    if not isinstance(event_key,str) or not re.fullmatch(r"[a-zA-Z0-9:._-]{8,120}",event_key):
        raise ValueError("Invalid idempotency key.")
    try:
        validate_email(recipient)
    except DjangoValidationError:
        raise ValueError("Invalid recipient.") from None
    template=EmailTemplate.objects.filter(key=template_key,is_active=True).first()
    if template is None:
        raise ValueError("No active event template.")
    audience="marketing" if template.category=="marketing" else "transactional"
    if audience=="marketing" and not marketing_consent:
        raise ValueError("Marketing requires documented recipient consent.")
    rendered=render(template,context)
    outbox,created=ConsoleMailOutbox.objects.get_or_create(idempotency_key=event_key,defaults={
        "template":template,"recipient":recipient,"audience":audience,
        **rendered,
    })
    if not created and (outbox.template_id!=template.pk or outbox.recipient!=recipient):
        raise ValueError("Conflicting idempotency key.")
    if created and audience=="transactional":
        from services.commercial_scheduler import wake
        wake("mail")
    return outbox,created


def queue_invoice_issued(invoice):
    """Atomically record an invoice event if its approved template is active.

    Never permit an email configuration error to mutate an issued invoice or
    block checkout. No transport is called, and a failed enqueue is logged.
    """
    import logging
    from django.utils import timezone
    from django.db import DatabaseError
    try:
        user=invoice.client
        name=(user.full_name or "").strip()
        due_date=invoice.due_date
        if timezone.is_naive(due_date):
            due_date=timezone.make_aware(due_date)
        context={
            "customer.first_name":name.split()[0] if name else "Customer",
            "customer.full_name":name or user.email,
            "invoice.number":str(invoice.invoice_number),
            **invoice_values(invoice),
            "invoice.due_date":timezone.localtime(due_date).strftime("%d %b %Y"),
            "company.name":"Octalve Cloud",
            "year":str(timezone.now().year),
        }
        # Nested atomic block uses a savepoint when checkout already owns one.
        with transaction.atomic():
            if not EmailTemplate.objects.filter(key="invoice_issued",is_active=True).exists():
                return False
            _,created=queue_templated_message(
                event_key=f"invoice:{invoice.pk}:issued",
                template_key="invoice_issued",recipient=user.email,
                context=context
            )
        return created
    except (ValueError, DjangoValidationError, DatabaseError):
        logging.getLogger(__name__).warning(
            "Active invoice email template rejected; delivery queued status unchanged",
            extra={"invoice_id":invoice.pk}
        )
        return False


def _transactional_event(event_key, template_key, user, context):
    """Only enqueue opt-in transactional templates; never call mail transport.

    A savepoint isolates rejected templates and mail database errors from the
    already verified financial or hosting transition. No historic replay.
    """
    import logging
    from django.db import DatabaseError
    from django.utils import timezone
    try:
        with transaction.atomic():
            if not EmailTemplate.objects.filter(
                    key=template_key, is_active=True,
                    category__in=("billing", "provisioning", "auth", "domains", "support")).exists():
                return False
            name = (user.full_name or "").strip()
            _, created = queue_templated_message(
                event_key=event_key, template_key=template_key, recipient=user.email,
                context={"customer.first_name": name.split()[0] if name else "Customer",
                         "customer.full_name": name or user.email,
                         "company.name": "Octalve Cloud", "year": str(timezone.now().year),
                         **context})
            return created
    except (ValueError, DjangoValidationError, DatabaseError):
        logging.getLogger(__name__).warning("Verified transactional notice could not be queued",
            extra={"event_key": event_key})
        return False


def queue_payment_confirmed(invoice, payment):
    """One receipt event for independently verified live settlement only."""
    from provisioning.authority import evaluate_payment_to_provisioning
    from django.utils import timezone
    if not evaluate_payment_to_provisioning(invoice, payment).approved:
        return False
    return _transactional_event(f"invoice:{invoice.pk}:payment_confirmed",
        "payment_confirmed", invoice.client, {
            "invoice.number": str(invoice.invoice_number),
            **invoice_values(invoice),
            "invoice.due_date": timezone.localtime(invoice.due_date).strftime("%d %b %Y"),
            "order.number": str(invoice.order.order_number),
        })


def queue_verified_hosting_notice(service):
    """Use the existing canonical mail outbox only after verified activation."""
    from django.conf import settings
    from notifications.hosting_ready import draft_hosting_ready, HostingNoticeRefused
    from django.utils import timezone
    if not getattr(settings, "CLOUD_HOSTING_READY_QUEUE_ENABLED", False):
        return False
    try:
        payload = draft_hosting_ready(service)
    except HostingNoticeRefused:
        return False
    actual = payload["service"]
    from notifications.hosting_ready import _console_origin
    return _transactional_event(payload["event_key"], "hosting_ready", actual.client, {
        "domain.name": actual.domain_name,
        "service.label": actual.label,
        "service.url": _console_origin() + f"/client/services/{actual.pk}",
        "service.renewal_date": timezone.localtime(actual.next_due_date).strftime("%d %b %Y"),
    })

def invoice_values(invoice):
    return {"invoice.amount_due":f"{invoice.currency} {invoice.amount_due:,.2f}",
            "invoice.total":f"{invoice.currency} {invoice.total:,.2f}",
            "invoice.currency":str(invoice.currency)}

def authentication_message(key,user,link):
    """Immediate auth transport; never store one-time token URLs in the outbox."""
    from django.db import DatabaseError
    from django.utils import timezone
    defaults={
        "verify_email":("Verify your Octalve Cloud email","Confirm your email address using this link within 24 hours:","If you did not request this, you can ignore this message."),
        "password_reset":("Reset your Octalve Cloud password","To reset your password, open this link within one hour:","If you did not request this, you can ignore this message."),
    }
    subject,instruction,warning=defaults[key]
    context={"customer.first_name":(user.full_name or "").split()[0] if (user.full_name or "").strip() else "Customer",
             "customer.full_name":user.full_name or "Customer","company.name":"Octalve Cloud","year":str(timezone.now().year)}
    try:
        template=EmailTemplate.objects.filter(key=key,is_active=True,category="auth").first()
        if template:
            # Rendering with a fixed URL obtains validated editable copy.
            edited=render(template,context,secure_url=link)
            # Mandatory instruction is included by the shared renderer.
            return edited
    except (ValueError,DatabaseError):
        pass
    text=instruction+"\n"+link+"\n\n"+warning
    return {"subject":subject,"body_text":text,
            "body_html":email_layout(heading=EVENTS[key][0],text=instruction+"\n\n"+warning,
                                      cta_label=EVENTS[key][1],cta_url=link)}
