"""Own-account contact details, password recovery, and email verification.

These endpoints never update financial truth or another user's profile.
Customer-facing email actions require an approved transactional mail transport.
"""
from datetime import timedelta
from urllib.parse import quote
import logging
import smtplib
import socket
import ssl

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AuthThrottleBucket

User = get_user_model()
VERIFY_SALT = "octalve-cloud-email-verification-v1"
VERIFY_TTL_SECONDS = 60 * 60 * 24
RECOVERY_TTL_SECONDS = 60 * 60


class OwnProfileSerializer(serializers.ModelSerializer):
    email_verified = serializers.SerializerMethodField()
    email = serializers.EmailField(read_only=True)

    class Meta:
        model = User
        fields = (
            "public_id", "public_reference", "email", "email_verified", "full_name", "phone_number",
            "company_name", "address", "city", "state", "country",
            "postal_code", "tax_id",
        )
        read_only_fields = ("email", "email_verified", "public_id", "public_reference")
        extra_kwargs = {
            "full_name": {"allow_blank": True, "required": False},
            "phone_number": {"allow_blank": True, "required": False},
            "company_name": {"allow_blank": True, "required": False},
            "address": {"allow_blank": True, "required": False},
            "city": {"allow_blank": True, "required": False},
            "state": {"allow_blank": True, "required": False},
            "country": {"allow_blank": True, "required": False},
            "postal_code": {"allow_blank": True, "required": False},
            "tax_id": {"allow_blank": True, "required": False},
        }

    def get_email_verified(self, obj):
        return obj.email_verified_at is not None

    def validate(self, attrs):
        writable = set(self.fields) - {"email", "email_verified", "public_id", "public_reference"}
        disallowed = set(self.initial_data) - writable
        if disallowed:
            raise serializers.ValidationError("Only contact and billing details can be changed.")
        for key, value in attrs.items():
            if isinstance(value, str):
                clean = value.strip()
                if any(ord(character) < 32 for character in clean):
                    raise serializers.ValidationError({key: "Invalid characters."})
                attrs[key] = clean
        return attrs


class OwnProfileView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(OwnProfileSerializer(request.user).data)

    def patch(self, request):
        serializer = OwnProfileSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


def email_transport_ready():
    if not getattr(settings, "CLOUD_ACCOUNT_EMAIL_ENABLED", False):
        return False
    from settings_registry.mail_runtime import account_sender
    try:
        if account_sender():
            return True
    except Exception:
        return False
    backend = getattr(settings, "EMAIL_BACKEND", "")
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "")
    # Account verification must never claim readiness for a file backend,
    # unauthenticated relay, missing credentials, or plaintext SMTP.
    smtp = backend == "django.core.mail.backends.smtp.EmailBackend"
    host = getattr(settings, "EMAIL_HOST", "")
    username = getattr(settings, "EMAIL_HOST_USER", "")
    password = getattr(settings, "EMAIL_HOST_PASSWORD", "")
    tls = getattr(settings, "EMAIL_USE_TLS", False)
    ssl = getattr(settings, "EMAIL_USE_SSL", False)
    port = getattr(settings, "EMAIL_PORT", 0)
    return bool(
        getattr(settings, "CLOUD_ACCOUNT_EMAIL_ENABLED", False)
        and smtp
        and isinstance(from_email, str) and "@" in from_email
        and isinstance(host, str) and bool(host.strip())
        and host.strip().lower() not in ("localhost", "127.0.0.1", "::1")
        and isinstance(username, str) and bool(username.strip())
        and isinstance(password, str) and bool(password)
        and isinstance(port, int) and 1 <= port <= 65535
        and bool(tls) != bool(ssl)
    )


def deliver_account_email(user,mail,link):
    from settings_registry.mail_runtime import account_sender,send_account_message
    sender=account_sender()
    if sender:
        return send_account_message(sender,user,mail,link)
    return send_mail(mail["subject"],mail["body_text"],settings.DEFAULT_FROM_EMAIL,[user.email],
                     fail_silently=False,html_message=mail["body_html"])


def public_origin():
    origin = str(getattr(settings, "FRONTEND_URL", "")).rstrip("/")
    if origin != "https://console.cloud.octalve.com":
        raise ValueError("Public account URL unavailable.")
    return origin


def throttle_identifier(scope, identity):
    from django.utils.crypto import salted_hmac
    return salted_hmac(
        "octalve-account-mail-" + scope, str(identity).lower(),
        secret=settings.SECRET_KEY, algorithm="sha256",
    ).hexdigest()


def reserve_email_attempt(scope, identity, limit=3, window_seconds=900):
    """Durable rate budget across serverless instances; fail closed on DB outage."""
    fingerprint = throttle_identifier(scope, identity)
    with transaction.atomic():
        bucket, _ = AuthThrottleBucket.objects.get_or_create(
            fingerprint=fingerprint,
            defaults={"expires_at": timezone.now() + timedelta(seconds=window_seconds)},
        )
        bucket = AuthThrottleBucket.objects.select_for_update().get(pk=fingerprint)
        now = timezone.now()
        if bucket.expires_at <= now:
            bucket.attempts = 0
            bucket.expires_at = now + timedelta(seconds=window_seconds)
        if bucket.attempts >= limit:
            return False
        bucket.attempts += 1
        bucket.save(update_fields=["attempts", "expires_at", "updated_at"])
    return True


def service_unavailable():
    return Response({"detail": "Account email service is temporarily unavailable."}, status=503)


def _smtp_failure_category(exc):
    """Fixed diagnostics only. Never disclose server responses, account IDs, URLs or keys."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "smtp_auth_failed"
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "sender_rejected"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "recipient_rejected"
    if isinstance(exc, ssl.SSLError):
        return "smtp_tls_failed"
    if isinstance(exc, smtplib.SMTPResponseException):
        if 400 <= exc.smtp_code < 500:
            return "smtp_temporary_rejection"
        if 500 <= exc.smtp_code < 600:
            return "smtp_provider_rejection"
    if isinstance(exc, (socket.timeout, TimeoutError, OSError,
                        smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected)):
        return "smtp_connection_failed"
    return "smtp_delivery_failed"


def verification_delivery_failed(request, exc):
    category = _smtp_failure_category(exc)
    # Intentionally omit exception text, traceback, recipient, request body and token:
    # SMTP library exceptions may embed raw server replies or message material.
    logging.getLogger(__name__).warning(
        "Account verification email unavailable: category=%s", category
    )
    response = service_unavailable()
    if request.user.is_superuser:
        response.data["diagnostic_code"] = category
    return response


class PasswordRecoveryRequestView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        email = str(request.data.get("email", "")).strip().lower()
        if not email or len(email) > 254:
            return Response({"email": ["Enter a valid email address."]}, status=400)
        if not email_transport_ready():
            return service_unavailable()
        try:
            origin = public_origin()
        except ValueError:
            return service_unavailable()
        if not reserve_email_attempt("password-reset", email):
            return Response({"detail": "Please try again later."}, status=429)

        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            link = origin + "/reset-password/confirm/" + quote(uid, safe="") + "/" + quote(token, safe="")
            try:
                from settings_registry.mail_authority import authentication_message
                mail=authentication_message("password_reset",user,link)
                deliver_account_email(user,mail,link)
            except Exception:
                # Same public result whether this email exists or the provider failed;
                # operator monitoring must inspect delivery errors without logging tokens.
                pass
        return Response(
            {"detail": "If the address belongs to an account, password recovery instructions will be sent."},
            status=202,
        )



class AccountEmailDeliveryStatusView(APIView):
    """Own-email status and whether runtime delivery configuration passes checks.

    This is only a configuration readback, not a claim that provider delivery,
    sender-domain DNS or mailbox ownership were independently tested.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({
            "email_verified": request.user.email_verified_at is not None,
            "delivery_configured": email_transport_ready(),
        })


class EmailVerificationRequestView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not email_transport_ready():
            return service_unavailable()
        user = request.user
        if user.email_verified_at:
            return Response({"email_verified": True})
        try:
            origin = public_origin()
        except ValueError:
            return service_unavailable()
        if not reserve_email_attempt("verification", user.pk):
            return Response({"detail": "Please try again later."}, status=429)
        token = signing.dumps(
            {"uid": user.pk, "email": user.email, "auth": user.get_session_auth_hash()},
            salt=VERIFY_SALT,
        )
        # The token is in a URL fragment, never sent to the frontend web server.
        link = origin + "/verify-email#token=" + quote(token, safe="")
        try:
            from settings_registry.mail_authority import authentication_message
            mail=authentication_message("verify_email",user,link)
            deliver_account_email(user,mail,link)
        except Exception as exc:
            return verification_delivery_failed(request, exc)
        return Response({"detail": "Verification instructions were sent."}, status=202)


class EmailVerificationConfirmView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        token = request.data.get("token")
        if not isinstance(token, str) or len(token) > 4096:
            return Response({"detail": "Verification link is invalid or expired."}, status=400)
        try:
            data = signing.loads(token, salt=VERIFY_SALT, max_age=VERIFY_TTL_SECONDS)
            if not isinstance(data, dict) or not isinstance(data.get("uid"), int):
                raise ValueError("Invalid token")
        except (signing.BadSignature, signing.SignatureExpired, ValueError, TypeError):
            return Response({"detail": "Verification link is invalid or expired."}, status=400)
        with transaction.atomic():
            user = User.objects.select_for_update().filter(pk=data["uid"], is_active=True).first()
            if (not user or user.email_verified_at or
                    user.email != data.get("email") or
                    user.get_session_auth_hash() != data.get("auth")):
                return Response({"detail": "Verification link is invalid or already used."}, status=400)
            user.email_verified_at = timezone.now()
            user.save(update_fields=["email_verified_at"])
        return Response({"email_verified": True}, status=200)
