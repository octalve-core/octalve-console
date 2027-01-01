"""B1 draft connection authority. No vendor HTTP or service provisioning."""
import os
import re
from django.conf import settings
from django.db import transaction, DatabaseError
from django.db.utils import OperationalError, ProgrammingError
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle
from rest_framework.exceptions import PermissionDenied, ValidationError, Throttled

from catalog.permissions import InternalSupplierAuthority
from .connection_models import IntegrationConnection, IntegrationCredentialVersion, IntegrationConnectionEvent
from .connection_specs import READBACK_ADAPTERS, SCHEMAS, public_catalog, validate_public_settings, validate_secrets
from .connection_vault import seal, vault, VaultUnavailable, unseal_version
from .connection_stepup import check_mutation, assert_admin
from .connection_audit import audit_key,append_event
from .connection_status import verification_receipts,safe_verification_status
from accounts.security_throttle import _spend as spend_durable_auth_attempt

class VaultMutationThrottle(BaseThrottle):
    """Cross-instance PostgreSQL security throttle, never process-local DRF cache."""
    def allow_request(self, request, view):
        if request.method=="GET":
            return True
        user=request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        try:
            # Shared by enrollment, confirmation, draft creation, rotation,
            # and revocation; the same account cannot circumvent the ceiling.
            retry=spend_durable_auth_attempt(
                "provider:vault_sensitive_action",str(user.pk),10,3600)
        except DatabaseError as exc:
            # Without the shared ledger, we cannot assert rate enforcement.
            raise VaultUnavailable() from exc
        if retry:
            raise Throttled(wait=retry)
        return True

def approved_draft_adapters():
    """The reviewed schemas govern encrypted intake. Runtime authority is separate."""
    return frozenset(SCHEMAS)


def require_write_authority(request):
    """Portable, fail-closed secure credential storage, never supplier execution.

    Production: explicitly qualified bootstrap KEK, dedicated audit + TOTP
    keys, verified PostgreSQL migration, authorized Super Admin/password/TOTP.
    Existing isolated DEBUG synthetic-review contract is preserved for CI.
    """
    if not getattr(settings,"CLOUD_PROVIDER_CONNECTION_WRITES_ENABLED",False):
        raise VaultUnavailable()
    synthetic=bool(
        getattr(settings,"DEBUG",False) and
        getattr(settings,"CLOUD_PROVIDER_SYNTHETIC_REVIEW_WRITES_ENABLED",False) and
        os.getenv("VERCEL_ENV","").lower() not in ("production","preview","development") and
        os.getenv("VERCEL","")!="1"
    )
    production=bool(
        not getattr(settings,"DEBUG",False) and
        getattr(settings,"CLOUD_PROVIDER_PRODUCTION_VAULT_APPROVED",False) and
        getattr(settings,"CLOUD_PROVIDER_CUSTODY_VERIFIED",False) and
        connection_database_qualified()
    )
    if not (synthetic or production):
        raise VaultUnavailable()
    user=request.user
    assert_admin(user)
    password=request.data.get("confirm_password")
    if not isinstance(password,str) or len(password)>512 or not user.check_password(password):
        raise PermissionDenied("Recent account password verification is required.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}",getattr(settings,"CLOUD_PROVIDER_VAULT_KEY_ID","")):
        raise VaultUnavailable()
    vault()
    audit_key()
    check_mutation(user,password,request.data.get("totp_code"))


def connection_database_qualified():
    """Never write vault ciphertext into a database without schema and audit guard.

    Separate operator evidence (migrations, key backup and restore) is still
    necessary; the database check only tests current technical capability.
    """
    from django.db import connection
    if connection.vendor!="postgresql":
        return False
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT COUNT(*) FROM django_migrations
                WHERE app='providers' AND name IN (
                  '0002_integration_draft_vault',
                  '0003_provider_vault_authenticator',
                  '0004_provider_event_integrity'
                )
            """)
            if cursor.fetchone()[0]!=3: return False
            cursor.execute("""
                SELECT COUNT(*) FROM pg_trigger t
                JOIN pg_proc p ON p.oid=t.tgfoid
                WHERE t.tgrelid='providers_integrationconnectionevent'::regclass
                  AND t.tgname='providers_event_append_only' AND NOT t.tgisinternal
                  AND t.tgenabled IN ('O', 'A')
                  AND t.tgtype=27 -- BEFORE UPDATE OR DELETE FOR EACH ROW
                  AND p.proname='providers_block_event_rewrite'
                  AND pg_get_functiondef(p.oid) LIKE '%RAISE EXCEPTION%'
            """)
            return cursor.fetchone()[0]==1
    except DatabaseError:
        return False

def clean_payload(data, expected):
    if not isinstance(data,dict) or set(data)!=expected:
        raise ValidationError({"detail":"Only documented connection fields are accepted."})
    return data

def safe_connection(row,receipts=None):
    from .registrar_balance import snapshot
    return {
        "id":str(row.pk),"adapter_key":row.adapter_key,"label":row.label,
        "environment":row.environment,"public_settings":row.public_settings,
        "state":row.state,"credential_configured":row.state=="draft",
        "credential_version":row.current_version,
        "supports_verification":row.adapter_key in READBACK_ADAPTERS,
        "hosting_policy_available": bool(row.adapter_key in ("directadmin","cpanel-whm")
            and row.environment=="live" and getattr(settings,"CLOUD_HOSTING_VENDOR_CREATE_ENABLED",False)),
        **safe_verification_status(row,receipts or {}),
        "supplier_balance":snapshot(row),
        "created_at":row.created_at.isoformat(),
        "updated_at":row.updated_at.isoformat(),
        "execution_enabled":False,
    }

@api_view(["GET"])
@permission_classes([InternalSupplierAuthority])
def connection_schemas(request):
    assert_admin(request.user)
    return Response({"integrations":public_catalog(),"execution_enabled":False})

@api_view(["GET","POST"])
@permission_classes([InternalSupplierAuthority])
@throttle_classes([VaultMutationThrottle])
def connections(request):
    assert_admin(request.user)
    if request.method=="GET":
        try:
            rows_query = IntegrationConnection.objects.order_by("-created_at","pk")
            if request.query_params.get("category") == "registrars":
                rows_query = rows_query.filter(adapter_key__in=(
                    "cloudflare-registrar", "cloudflare-registrar-live", "resellerclub", "namecheap", "opensrs", "spaceship", "dynadot", "nira"))
            rows=list(rows_query[:51])
        except (OperationalError, ProgrammingError):
            return Response({"detail":"Connection registry is not available yet."},status=503)
        receipts=verification_receipts(rows[:50])
        return Response({"results":[safe_connection(x,receipts) for x in rows[:50]],
                         "truncated":len(rows)>50,"execution_enabled":False})
    require_write_authority(request)
    data=clean_payload(request.data,{"adapter_key","label","environment","public_settings","secrets","confirm_password","totp_code"})
    adapter=data["adapter_key"]
    if adapter not in SCHEMAS:
        raise ValidationError({"adapter_key":"Adapter is not supported for secure draft storage."})
    label=data["label"]
    if not isinstance(label,str) or not 2<=len(label)<=120 or label!=label.strip():
        raise ValidationError({"label":"Enter a descriptive connection name."})
    if data["environment"] not in ("test","live"):
        raise ValidationError({"environment":"Choose test or live."})
    public=validate_public_settings(adapter,data["public_settings"])
    secrets=validate_secrets(adapter,data["secrets"],data["environment"])
    with transaction.atomic():
        row=IntegrationConnection.objects.create(adapter_key=adapter,label=label,
            environment=data["environment"],public_settings=public,
            state="draft",current_version=1,created_by=request.user)
        IntegrationCredentialVersion.objects.create(connection=row,version=1,
            key_id=settings.CLOUD_PROVIDER_VAULT_KEY_ID,ciphertext=seal(adapter,row.pk,1,secrets,public_settings=row.public_settings,environment=row.environment))
        append_event(row,request.user,"draft_created",1)
    return Response(safe_connection(row),status=status.HTTP_201_CREATED,
                    headers={"Cache-Control":"no-store"})

@api_view(["GET"])
@permission_classes([InternalSupplierAuthority])
def connection_detail(request, connection_id):
    assert_admin(request.user)
    try:
        row=IntegrationConnection.objects.get(pk=connection_id)
    except IntegrationConnection.DoesNotExist:
        return Response({"detail":"Connection not found."},status=404)
    except (OperationalError, ProgrammingError):
        return Response({"detail":"Connection registry is not available yet."},status=503)
    return Response(safe_connection(row,verification_receipts([row])),headers={"Cache-Control":"no-store"})

def supplier_in_flight(row):
    """Do not invalidate a paid grant or an uncertain write during routine rotation.

    Revocation must remain available even when a supplier is offline.
    """
    if row.environment != "live":
        return False
    if row.adapter_key in ("digitalocean", "hetzner", "vultr"):
        from orders.models import OrderItem
        from services.models import Service
        return OrderItem.objects.filter(item_type="vps", order__status="paid",
            metadata__compute_order_v1__payload__policy__connection=str(row.pk)).exists() or Service.objects.filter(
            service_type="vps", metadata__compute_resource_v1__payload__connection=str(row.pk),
            metadata__hosting_lifecycle_v1__state="dispatched_uncertain").exists()
    if row.adapter_key in ("resellerclub", "cloudflare-registrar-live", "namecheap", "opensrs", "spaceship", "dynadot"):
        from django.core import signing
        from django.db.models import Q
        from domains.models import Domain
        from domains.live_registration import KEY, SALT
        active = Domain.objects.filter(registrar=row.adapter_key, management_kind="registrar").filter(
            Q(metadata__live_domain_registration_v1__state="uncertain") |
            Q(metadata__live_domain_registration_v1__state="queued", order_item__order__status="paid") |
            Q(metadata__registrar_nameserver_change_v1__state="uncertain") |
            Q(metadata__registrar_protection_change_v1__state="uncertain") |
            Q(metadata__registrar_renewal_v1__state__in=["queued", "uncertain"]))
        for metadata in active.values_list("metadata", flat=True).iterator(chunk_size=100):
            try:
                route = signing.loads(metadata[KEY]["grant"], salt=SALT)["route"]
                if route["connection_id"] == str(row.pk) and route["credential_version"] == row.current_version:
                    return True
            except (signing.BadSignature, KeyError, TypeError, ValueError):
                return True
    return False


@api_view(["POST"])
@permission_classes([InternalSupplierAuthority])
@throttle_classes([VaultMutationThrottle])
def rotate_connection(request, connection_id):
    require_write_authority(request)
    data=clean_payload(request.data,{"secrets","confirm_password","totp_code"})
    with transaction.atomic():
        try:
            row=IntegrationConnection.objects.select_for_update().get(pk=connection_id)
        except IntegrationConnection.DoesNotExist:
            return Response({"detail":"Connection not found."},status=404)
        if row.state!="draft":
            return Response({"detail":"Revoked connection cannot be rotated."},status=409)
        secrets=validate_secrets(row.adapter_key,data["secrets"],row.environment)
        if supplier_in_flight(row):
            return Response({"detail":"Reconcile pending supplier operations before rotating this credential."},status=409)
        next_version=row.current_version+1
        if next_version>65535:
            raise ValidationError({"detail":"Maximum credential versions reached."})
        old=IntegrationCredentialVersion.objects.select_for_update().get(connection=row,version=row.current_version,revoked_at__isnull=True)
        # Do not allow a fresh MFA rotation to silently bless a substituted
        # hosting destination. The old AEAD must authenticate it first.
        if row.adapter_key in ("directadmin","cpanel-whm","namecheap","opensrs","spaceship","dynadot","nira","digitalocean","hetzner","vultr"):
            unseal_version(old)
        encrypted=seal(row.adapter_key,row.pk,next_version,secrets,
            public_settings=row.public_settings,environment=row.environment)
        old.revoked_at=timezone.now()
        old.save(update_fields=["revoked_at"])
        IntegrationCredentialVersion.objects.create(connection=row,version=next_version,
            key_id=settings.CLOUD_PROVIDER_VAULT_KEY_ID,ciphertext=encrypted)
        row.current_version=next_version
        row.save(update_fields=["current_version","updated_at"])
        append_event(row,request.user,"credential_rotated",next_version)
        _disarm_hosting_supplier(row)
    return Response(safe_connection(row),headers={"Cache-Control":"no-store"})

@api_view(["POST"])
@permission_classes([InternalSupplierAuthority])
@throttle_classes([VaultMutationThrottle])
def revoke_connection(request, connection_id):
    require_write_authority(request)
    clean_payload(request.data,{"confirm_password","totp_code"})
    with transaction.atomic():
        try:
            row=IntegrationConnection.objects.select_for_update().get(pk=connection_id)
        except IntegrationConnection.DoesNotExist:
            return Response({"detail":"Connection not found."},status=404)
        if row.state=="revoked":
            return Response({"detail":"Connection already revoked."},status=409)
        now=timezone.now()
        IntegrationCredentialVersion.objects.filter(connection=row,revoked_at__isnull=True).update(revoked_at=now)
        row.state="revoked"
        row.save(update_fields=["state","updated_at"])
        append_event(row,request.user,"credential_revoked",row.current_version)
        _disarm_hosting_supplier(row)
    return Response(safe_connection(row),headers={"Cache-Control":"no-store"})


def _disarm_hosting_supplier(row):
    # Rotation/revocation stops new sales and dispatch until current inventory
    # and the new credential generation have been approved. No service deletion.
    if row.adapter_key in ("directadmin","cpanel-whm"):
        from .models import Provider,ProviderPackage
        suppliers=Provider.objects.filter(config__hosting_vault_connection_id=str(row.pk))
        ProviderPackage.objects.filter(provider__in=suppliers).update(is_active=False)
        suppliers.update(status="inactive")

