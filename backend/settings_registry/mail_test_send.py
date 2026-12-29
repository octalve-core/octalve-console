"""Owner-only self-addressed delivery qualification through the canonical outbox."""
import hashlib
import json
import re
import uuid
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core import signing
from django.db import transaction
from django.utils import timezone
from audit.models import AuditLog
from .models import ConsoleMailOutbox
from .mail_authority import render, TOKENS
from .communication_brand import CONSOLE

SALT = "octalve-mail-self-test-v1"


def fingerprint(message):
    values = [message.idempotency_key, message.template_id, message.recipient,
              message.subject, message.body_text, message.body_html]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def eligible_owner(user):
    return bool(user and user.is_active and user.is_superuser and user.is_staff
                and user.role == "admin" and user.email_verified_at)


def current_test(message):
    match = re.fullmatch(r"selftest:([1-9][0-9]{0,18}):[0-9a-f]{32}", message.idempotency_key)
    if not match or message.created_at < timezone.now()-timedelta(hours=1):
        return False
    actor = get_user_model().objects.filter(pk=int(match[1])).first()
    if not eligible_owner(actor) or actor.email != message.recipient:
        return False
    audit = AuditLog.objects.filter(actor=actor, action="mail_self_test_queued",
                                   entity_type="ConsoleMailOutbox", entity_id=str(message.pk)).first()
    try:
        return bool(audit and signing.loads(audit.details["proof"], salt=SALT, max_age=3600)
                    == fingerprint(message))
    except (KeyError, TypeError, signing.BadSignature):
        return False


@transaction.atomic
def queue_self_test(user, template):
    actor = get_user_model().objects.select_for_update().get(pk=user.pk)
    if not eligible_owner(actor):
        raise ValueError("A verified Super Admin email address is required.")
    prefix = f"selftest:{actor.pk}:"
    if ConsoleMailOutbox.objects.filter(idempotency_key__startswith=prefix,
             created_at__gte=timezone.now()-timedelta(hours=1)).count() >= 3:
        raise ValueError("Three previews per hour are permitted.")
    result = render(template, TOKENS, secure_url=CONSOLE+"/client")
    result["subject"] = ("[Test] "+result["subject"])[:255]
    message = ConsoleMailOutbox.objects.create(template=template, recipient=actor.email,
               audience="transactional", idempotency_key=prefix+uuid.uuid4().hex, **result)
    AuditLog.objects.create(actor=actor, action="mail_self_test_queued",
               entity_type="ConsoleMailOutbox", entity_id=str(message.pk),
               entity_name="Owner email preview", details={"proof": signing.dumps(fingerprint(message),salt=SALT)})
    from services.commercial_scheduler import wake
    wake("mail")
    return message

def attempt_self_test(message, sender):
    """Only the caller's signed self-test, never drain the general queue."""
    from .mail_runtime import _known_suppressed,_suppression_readback
    from .mail_dispatch import deliver_queued_once
    from .brevo_transport import SenderRefused
    from providers.connection_vault import VaultUnavailable
    from providers.connection_models import IntegrationConnection
    from django.db import DatabaseError
    if not current_test(message):
        return
    try:
        if _known_suppressed(message.recipient) or _suppression_readback(sender,message.recipient):
            ConsoleMailOutbox.objects.filter(pk=message.pk,status="queued").update(
                status="suppressed",last_error_code="recipient_suppressed",next_attempt_at=None)
            return
    except (SenderRefused,VaultUnavailable,DatabaseError,IntegrationConnection.DoesNotExist,KeyError,ValueError,TypeError):
        # The signed queued record can be retried by the existing worker within
        # its validity window; no other customer mail is touched.
        return
    deliver_queued_once(message.pk,senders=[sender])
