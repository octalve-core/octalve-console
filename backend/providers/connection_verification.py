"""INT-02 server-only supplier credential readback. NO supplier mutations.

Only reviewed adapter keys can be verified, each with a code-owned fixed
origin. Decrypted credentials never appear in a browser response or logs.
"""
import json

import requests
from django.db import DatabaseError,transaction
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import PermissionDenied,ValidationError
from rest_framework.response import Response

from catalog.permissions import InternalSupplierAuthority
from .connection_specs import READBACK_ADAPTERS
from .connection_audit import verify_chain
from .connection_models import IntegrationConnection,IntegrationCredentialVersion
from .connection_stepup import assert_admin,check_mutation
from .connection_views import VaultMutationThrottle, connection_database_qualified
from .connection_vault import VaultUnavailable,unseal_version
from .cloudflare_int01 import CloudflareINT01, FixedCloudflareTransport, CloudflareINT01Denied
from audit.models import AuditLog
from .public_google import PublicGoogleUnavailable, page_speed, verify_gemini
from .web_risk import WebRiskUnavailable, lookup as web_risk_lookup
from .resellerclub_sandbox import ResellerClubUnavailable, verify_sandbox, verify_credentials
from .hosting_inventory import read_inventory, stage_inventory, ADAPTERS as HOSTING_ADAPTERS
from .inventory import InventoryError
from .nira_epp import EPPUnavailable

class ProviderReadbackFailed(ValueError):
    def __str__(self):
        return "Provider credential verification could not be completed."

def brevo_readback(api_key):
    """Credential validation only. Does not send mail or disclose account data."""
    if not isinstance(api_key,str) or len(api_key)<12:
        raise ProviderReadbackFailed()
    session=requests.Session()
    session.trust_env=False
    session.headers.clear()
    try:
        response=session.get("https://api.brevo.com/v3/account",
            headers={"api-key":api_key,"Accept":"application/json"},
            timeout=(3,8),verify=True,allow_redirects=False,stream=True)
        with response:
            if response.status_code!=200: raise ProviderReadbackFailed()
            result=bytearray()
            for chunk in response.iter_content(chunk_size=8192):
                result.extend(chunk)
                if len(result)>65536: raise ProviderReadbackFailed()
            obj=json.loads(bytes(result).decode("utf-8"))
            # One documented account identifier is needed, but never returned.
            if not isinstance(obj,dict) or not isinstance(obj.get("email"),str) or "@" not in obj["email"]:
                raise ProviderReadbackFailed()
            return {"authenticated":True,"delivery_enabled":False,"read_only":True}
    except (requests.RequestException,ValueError,UnicodeError) as exc:
        raise ProviderReadbackFailed() from exc
    finally:
        session.close()

def paystack_readback(secret_key, environment, *, session_factory=None):
    """Paystack documented GET /balance authenticates a key without charging.

    Responses may contain merchant balances: validate shape then discard them.
    Fixed HTTPS origin, no redirect, proxies or unbounded responses. Key never
    leaves the server except to the official Paystack API via TLS.
    """
    prefix="sk_test_" if environment=="test" else "sk_live_" if environment=="live" else None
    if not prefix or not isinstance(secret_key,str) or not secret_key.startswith(prefix):
        raise ProviderReadbackFailed()
    session=(session_factory or requests.Session)()
    session.trust_env=False
    session.headers.clear()
    try:
        response=session.get(
            "https://api.paystack.co/balance",
            headers={"Authorization":"Bearer "+secret_key,"Accept":"application/json"},
            timeout=(3,8),verify=True,allow_redirects=False,stream=True)
        with response:
            if response.status_code!=200:
                raise ProviderReadbackFailed()
            limit=response.headers.get("Content-Length","")
            if limit and (not str(limit).isdigit() or int(limit)>32768):
                raise ProviderReadbackFailed()
            buf=bytearray()
            for chunk in response.iter_content(chunk_size=4096):
                buf.extend(chunk)
                if len(buf)>32768:
                    raise ProviderReadbackFailed()
            data=json.loads(bytes(buf).decode("utf-8"))
            if (not isinstance(data,dict) or data.get("status") is not True
                    or not isinstance(data.get("data"),list)):
                raise ProviderReadbackFailed()
            return {"authenticated":True,"read_only":True,
                    "payment_collection_enabled":False,"environment":environment}
    except (requests.RequestException,ValueError,UnicodeError,TypeError) as exc:
        raise ProviderReadbackFailed() from exc
    finally:
        session.close()


@api_view(["POST"])
@permission_classes([InternalSupplierAuthority])
@throttle_classes([VaultMutationThrottle])
def verify_connection(request,connection_id):
    assert_admin(request.user)
    probe = "registry_domain" in request.data
    if set(request.data) - {"registry_domain"} != {"confirm_password","totp_code"}:
        raise ValidationError({"detail":"Only password and authenticator code are accepted."})
    # This is not an alternate secret-entry path. It works only with
    # independently qualified encrypted database storage and key custody.
    from django.conf import settings
    if not (settings.CLOUD_PROVIDER_CONNECTION_WRITES_ENABLED and
            settings.CLOUD_PROVIDER_PRODUCTION_VAULT_APPROVED and
            settings.CLOUD_PROVIDER_CUSTODY_VERIFIED and
            not settings.DEBUG and connection_database_qualified()):
        raise VaultUnavailable()
    check_mutation(request.user,request.data["confirm_password"],request.data["totp_code"])
    try:
        row=IntegrationConnection.objects.get(pk=connection_id,state="draft")
    except IntegrationConnection.DoesNotExist:
        return Response({"detail":"Connection draft not found."},status=404)
    if probe and (row.adapter_key != "nira" or not isinstance(request.data["registry_domain"], str)):
        raise ValidationError("Registry checks require a NiRA connection and a .ng name.")
    if row.adapter_key not in READBACK_ADAPTERS:
        return Response({"detail":"A certified read-only verification adapter is not yet available."},status=409)
    try:
        verify_chain(row)
        version=IntegrationCredentialVersion.objects.select_related("connection").get(
            connection=row,version=row.current_version,revoked_at__isnull=True)
        secrets=unseal_version(version)
        if row.adapter_key in HOSTING_ADAPTERS:
            offers=read_inventory(row,secrets)
            proof=stage_inventory(row,offers,request.user)
            return Response({"verified":True,"adapter_key":row.adapter_key,
                "credential_version":row.current_version,"execution_enabled":False,
                "checked_at":timezone.now().isoformat(),"evidence":proof},
                headers={"Cache-Control":"private, no-store"})
        elif row.adapter_key=="cloudflare-dns":
            connector=CloudflareINT01(row.public_settings["account_id"],
                FixedCloudflareTransport(secrets["api_token"]))
            proof=connector.dns_readback(row.public_settings["zone_id"])
        elif row.adapter_key=="cloudflare-registrar":
            connector=CloudflareINT01(row.public_settings["account_id"],
                FixedCloudflareTransport(secrets["api_token"]))
            proof=connector.sandbox_readback()
        elif row.adapter_key=="cloudflare-registrar-live":
            if row.environment!="live":
                raise ProviderReadbackFailed()
            connector=CloudflareINT01(row.public_settings["account_id"],FixedCloudflareTransport(secrets["api_token"]))
            proof=connector.live_domain_check("example.com")
        elif row.adapter_key=="google-gemini":
            proof = verify_gemini(secrets["api_key"])
        elif row.adapter_key=="google-pagespeed":
            page_speed(secrets["api_key"], "https://example.com/", "mobile")
            proof = {"performance_api": "reachable"}
        elif row.adapter_key=="google-web-risk":
            web_risk_lookup(secrets["api_key"], "https://example.com/")
            proof = {"lookup_api": "reachable"}
        elif row.adapter_key=="resellerclub":
            proof=(verify_credentials if row.environment=="live" else verify_sandbox)(row.public_settings["reseller_id"],secrets["api_key"],row.environment)
        elif row.adapter_key in ("namecheap", "opensrs"):
            from .extra_registrar_readback import verify_registrar_access
            proof = verify_registrar_access(row.adapter_key, row.public_settings, secrets["api_key"], row.environment)
        elif row.adapter_key == "nira":
            from .nira_epp import verify_access
            proof = verify_access(row.public_settings, secrets, row.environment,
                                  **({"domain":request.data["registry_domain"]} if probe else {}))
        elif row.adapter_key in ("spaceship", "dynadot"):
            from .modern_registrar_inventory import verify_access
            proof = verify_access(row.adapter_key, secrets, row.environment)
        elif row.adapter_key=="brevo":
            proof=brevo_readback(secrets["api_key"])
        elif row.adapter_key=="resend":
            from settings_registry.resend_transport import verify_domain,SenderRefused
            try:
                verify_domain(row.public_settings["sending_domain"],secrets["api_key"])
            except SenderRefused:
                raise ProviderReadbackFailed() from None
            proof={"authenticated":True,"domain_verified":True,"delivery_enabled":False,"read_only":True}
        elif row.adapter_key in ("digitalocean","hetzner","vultr"):
            from .cloud_vps_readback import verify_cloud_access
            if row.environment!="live":
                raise ProviderReadbackFailed()
            proof=verify_cloud_access(row.adapter_key,secrets["api_key" if row.adapter_key=="vultr" else "api_token"])
        elif row.adapter_key in ("flutterwave","monnify"):
            from payments.alternative_transport import verify_access,AlternativeUnavailable
            try:proof=verify_access(row.adapter_key,secrets,row.environment)
            except AlternativeUnavailable:raise ProviderReadbackFailed() from None
        elif row.adapter_key=="paystack":
            proof=paystack_readback(secrets["secret_key"],row.environment)
        else:
            raise ProviderReadbackFailed()
    except (EPPUnavailable,InventoryError,IntegrationConnection.DoesNotExist,ResellerClubUnavailable,CloudflareINT01Denied,ProviderReadbackFailed,WebRiskUnavailable,PublicGoogleUnavailable,VaultUnavailable,
            IntegrationCredentialVersion.DoesNotExist,KeyError,DatabaseError):
        return Response({"verified":False,"detail":"Credential readback failed or could not be certified."},
            status=503,headers={"Cache-Control":"private, no-store"})
    try:
        with transaction.atomic():
            current=IntegrationConnection.objects.select_for_update().get(pk=row.pk)
            if (current.state!="draft" or current.current_version!=row.current_version
                    or current.adapter_key!=row.adapter_key or current.environment!=row.environment
                    or current.public_settings!=row.public_settings or current.updated_at!=row.updated_at
                    or not IntegrationCredentialVersion.objects.filter(pk=version.pk,
                        connection=current,version=current.current_version,revoked_at__isnull=True).exists()):
                raise VaultUnavailable()
            verify_chain(current)
            if current.adapter_key == "dynadot":
                from .registrar_balance import record_locked
                record_locked(current, proof["balances"])
            AuditLog.objects.create(actor=request.user,action="provider_connection_test",
                entity_type="IntegrationConnection",entity_id=str(row.pk),
                entity_name=row.adapter_key,details={
                    "adapter":row.adapter_key,"credential_version":row.current_version,
                    "verified":True,"read_only":True,"execution_enabled":False,
                    "checked_at":timezone.now().isoformat()})
    except (DatabaseError,VaultUnavailable,IntegrationConnection.DoesNotExist):
        return Response({"verified":False,"detail":"Supplier connection changed or its audit receipt failed."},
            status=503,headers={"Cache-Control":"private, no-store"})
    return Response({"verified":True,"adapter_key":row.adapter_key,
        "credential_version":row.current_version,"execution_enabled":False,
        "checked_at":timezone.now().isoformat(),"evidence":proof},
        headers={"Cache-Control":"private, no-store"})
