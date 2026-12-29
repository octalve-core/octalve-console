"""Ownership-bound parking and HTTPS forwarding for the portable domain edge.

Existing Domain remains the ownership authority; a fresh dual-resolver DNS
proof binds the selected hostname to the actual edge address. No backend
fetch of destinations, no generic redirects on the API or Console origin.
"""
import ipaddress
import os
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import urlsplit, urlunsplit

import requests
from django.core import signing
from django.db import transaction
from django.views.decorators.debug import sensitive_variables
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import PermissionDenied, Throttled, ValidationError
from rest_framework.response import Response

from accounts.security_throttle import _spend
from audit.models import AuditLog
from providers.pinned_egress import public_ip
from .dns_authority import RESOLVERS, hostname
from .models import Domain

KEY = "domain_edge_v1"
SALT = "octalve.domain-edge.v1"
TTL = timedelta(days=2)
REFRESH = timedelta(hours=12)
TOKEN = re.compile(r"octalve-edge=[0-9a-f]{48}\Z")
RESERVED = ("octalve.com", "octalve.cloud", "localhost", "local", "test", "invalid", "example", "internal", "onion")


def reserved(host):
    return any(host == item or host.endswith("."+item) for item in RESERVED)


def addresses():
    if os.getenv("CLOUD_DOMAIN_EDGE_ENABLED") != "1":
        return {}
    try:
        values = {}
        for kind, version in ((1,4),(28,6)):
            raw = os.getenv("CLOUD_DOMAIN_EDGE_IPV"+str(version),"")
            if not raw and version == 6:
                continue
            ip = ipaddress.ip_address(public_ip(raw))
            if not ip.is_global or ip.version != version:
                return {}
            values[kind] = str(ip)
        return values
    except ValueError:
        return {}


def destination(value, source):
    if not isinstance(value,str) or not 1 <= len(value) <= 2048 or any(ord(c)<33 or ord(c)>126 for c in value) or "\\" in value:
        raise ValueError("Enter a public HTTPS destination.")
    try:
        url = urlsplit(value)
        host = hostname(url.hostname)
        if (url.scheme != "https" or url.username is not None or url.password is not None
                or url.port not in (None,443) or reserved(host) or host == source
                or url.netloc.lower() not in (host,host+":443")):
            raise ValueError()
        # Block literal IPv4 and alternate numeric host spellings as well.
        if not re.search(r"[a-z]", host.split(".")[-1]):
            raise ValueError()
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError()
        return urlunsplit(("https",host,url.path or "/",url.query,url.fragment))
    except ValueError:
        raise ValueError("Enter a public HTTPS destination.") from None


def eligible(domain):
    try:
        return (domain.is_active and domain.client.is_active and
            domain.client.role == "client" and domain.client.email_verified_at is not None
            and not reserved(hostname(domain.domain_name)) and
            ((domain.status == "active" and domain.management_kind == "registrar"
             and domain.expiry_date is not None and domain.expiry_date > timezone.now())
             or (domain.status == "dns_only" and domain.management_kind == "dns_only")))
    except ValueError:
        return False


def identity(domain):
    return {"domain":domain.domain_name,"owner":str(domain.client_id),"id":str(domain.public_id)}


def load(domain):
    try:
        record = signing.loads(domain.metadata[KEY]["signature"], salt=SALT)
        if record["identity"] != identity(domain) or not TOKEN.fullmatch(record["token"]):
            return None
        if record["mode"] not in ("parking","forwarding"):
            return None
        if record["mode"] == "forwarding" and destination(record["destination"],domain.domain_name) != record["destination"]:
            return None
        return record
    except (KeyError, TypeError, ValueError, signing.BadSignature):
        return None


def active(domain, record=None):
    record = record or load(domain)
    try:
        checked = parse_datetime(record["checked_at"])
        return bool(eligible(domain) and addresses() and record["addresses"] == {str(k):v for k,v in addresses().items()}
            and record["verified"] is True and checked and checked <= timezone.now()
            and checked > timezone.now()-TTL)
    except (KeyError,TypeError,ValueError):
        return False


def _save(domain, record):
    domain.metadata = {**domain.metadata, KEY: {"signature":signing.dumps(record,salt=SALT),
                                               "checked_at":record.get("checked_at") or ""}}
    domain.save(update_fields=["metadata","updated_at"])


def _query(endpoint, qname, kind):
    if endpoint not in RESOLVERS:
        raise ValueError()
    with requests.Session() as session:
        session.trust_env = False
        with session.get(endpoint,params={"name":qname,"type":str(kind),"cd":"false"},
                         headers={"Accept":"application/dns-json"}, timeout=(2,4),
                         allow_redirects=False,stream=True) as reply:
            if reply.status_code != 200:
                raise ValueError()
            data = bytearray()
            for part in reply.iter_content(4096):
                data.extend(part)
                if len(data)>32768:
                    raise ValueError()
            import json
            packet = json.loads(data)
    if (packet.get("Status") != 0 or packet.get("TC") is not False or packet.get("CD") is not False
        or not isinstance(packet.get("Question"),list) or len(packet["Question"]) != 1
        or packet["Question"][0].get("name","").lower().rstrip(".") != qname
        or packet["Question"][0].get("type") != kind):
        raise ValueError()
    values = []
    for answer in packet.get("Answer",[]):
        if answer.get("name","").lower().rstrip(".") != qname:
            raise ValueError()
        if answer.get("type") == 46:
            continue
        if answer.get("type") != kind or not isinstance(answer.get("data"),str):
            raise ValueError()
        values.append(answer["data"])
    return values


def verify_dns(host, token, expected):
    if not expected or not TOKEN.fullmatch(token):
        return False
    try:
        jobs = [(resolver,qname,kind) for resolver in RESOLVERS
                for qname,kind in (("_octalve-edge."+host,16),(host,1),(host,28))]
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda args:_query(*args),jobs))
        for i in (0,3):
            txt,ipv4,ipv6=results[i:i+3]
            if token not in [x.removeprefix('"').removesuffix('"') for x in txt]:
                return False
            if set(ipv4) != {expected[1]} or {str(ipaddress.ip_address(x)) for x in ipv6} != ({expected[28]} if 28 in expected else set()):
                return False
        return True
    except (requests.RequestException,ValueError,TypeError,KeyError,AttributeError):
        return False


def snapshot(domain):
    record = load(domain)
    expected = addresses()
    return {"available":bool(expected and eligible(domain)),
        "mode":record["mode"] if record else "off",
        "destination":record["destination"] if record else "",
        "active":active(domain,record),
        "txt_name":"_octalve-edge."+domain.domain_name,
        "txt_value":record["token"] if record else "",
        "ipv4":expected.get(1),"ipv6":expected.get(28),
        "checked_at":record.get("checked_at") if record else None}


@sensitive_variables("data","password")
def manage(request,domain):
    if (request.user.role != "client" or request.user.pk != domain.client_id or
            not request.user.is_active or request.user.email_verified_at is None):
        raise PermissionDenied("This domain is not available in your account.")
    headers={"Cache-Control":"private, no-store"}
    if request.method == "GET":
        return Response(snapshot(domain),headers=headers)
    if _spend("domain:edge",str(request.user.pk),12,3600):
        raise Throttled(wait=3600)
    data=request.data
    if not isinstance(data,dict) or data.get("action") not in ("configure","verify","disable"):
        raise ValidationError("Choose a domain website action.")
    password=data.get("password")
    if not isinstance(password,str) or len(password)>512 or not request.user.check_password(password):
        raise PermissionDenied("Confirm your account password.")
    action=data["action"]
    if action == "verify":
        record=load(domain)
        if set(data)!={"action","password"} or not eligible(domain) or not record or not addresses():
            raise ValidationError("Configure the domain website first.")
        verified=verify_dns(domain.domain_name,record["token"],addresses())
        with transaction.atomic():
            locked=Domain.objects.select_for_update().get(pk=domain.pk)
            if not eligible(locked) or load(locked)!=record or locked.client_id!=request.user.pk:
                raise PermissionDenied("Domain configuration changed.")
            _save(locked,{**record,"verified":verified,"checked_at":timezone.now().isoformat(),
                          "addresses":{str(k):v for k,v in addresses().items()}})
            AuditLog.objects.create(actor=request.user,action="domain_edge_verified",entity_type="Domain",
                                  entity_id=str(domain.pk),entity_name=domain.domain_name,details={"verified":verified})
        return Response(snapshot(locked),headers=headers)
    with transaction.atomic():
        locked=Domain.objects.select_for_update().get(pk=domain.pk)
        if locked.client_id!=request.user.pk:
            raise PermissionDenied()
        if action == "disable":
            if set(data)!={"action","password"}:
                raise ValidationError("Invalid disable request.")
            locked.metadata={k:v for k,v in locked.metadata.items() if k!=KEY}
            locked.save(update_fields=["metadata","updated_at"])
        else:
            if set(data)!={"action","mode","destination","password"} or data["mode"] not in ("parking","forwarding") or not eligible(locked) or not addresses():
                raise ValidationError("Domain website service is not available.")
            try:
                target=destination(data["destination"],locked.domain_name) if data["mode"]=="forwarding" else ""
            except ValueError as exc:
                raise ValidationError(str(exc)) from None
            _save(locked,{"identity":identity(locked),"token":"octalve-edge="+secrets.token_hex(24),
                          "mode":data["mode"],"destination":target,"verified":False,
                          "checked_at":None,"addresses":{}})
        AuditLog.objects.create(actor=request.user,action="domain_edge_"+action,entity_type="Domain",entity_id=str(domain.pk),entity_name=domain.domain_name,details={})
    return Response(snapshot(locked),headers=headers)


def run_due(limit=4):
    """Bounded revalidation on the existing durable usage-worker lease."""
    expected=addresses()
    if not expected:
        return {}
    rows=Domain.objects.filter(is_active=True,metadata__has_key=KEY,
        metadata__domain_edge_v1__checked_at__lt=(timezone.now()-REFRESH).isoformat()).order_by(
            "metadata__domain_edge_v1__checked_at","pk")[:limit]
    count=failed=0
    for domain in rows:
        record=load(domain)
        verified=bool(record and eligible(domain) and verify_dns(domain.domain_name,record["token"],expected))
        if not record:
            continue
        with transaction.atomic():
            locked=Domain.objects.select_for_update().get(pk=domain.pk)
            if load(locked)!=record:
                continue
            _save(locked,{**record,"verified":verified and eligible(locked),
                          "checked_at":timezone.now().isoformat(),"addresses":{str(k):v for k,v in expected.items()}})
        count+=1
        failed+=int(not verified)
    return {"edge_checked":count,"edge_unverified":failed}
