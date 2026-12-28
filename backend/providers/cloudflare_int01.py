"""INT-01 Cloudflare connector: fixed-origin, bounded, API-token-only operations.

Does not use or write legacy Provider secrets. Live DNS requests are read-only.
Sandbox registration is an explicitly gated operator-only simulation, never a
paid domain, active Django Domain, billable order, or customer entitlement.
Cloudflare API docs: /resources/registrar_sandbox/ and /resources/zones/.
"""
import hashlib
import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

import requests

API_ORIGIN = "https://api.cloudflare.com/client/v4"
HEX_ID = re.compile(r"[a-fA-F0-9]{32}\Z")
DOMAIN = re.compile(r"(?=.{4,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:com|net)\Z")
ALLOWED_STATES = {"pending", "in_progress", "action_required", "blocked", "succeeded", "failed"}
MAX_REPLY_BYTES = 131072
DNS_PAGE_SIZE = 100
MAX_DNS_RECORDS = 1000

class CloudflareINT01Denied(ValueError):
    def __str__(self):
        return "Cloudflare connection or sandbox verification was refused."

def require_id(value):
    if not isinstance(value, str) or not HEX_ID.fullmatch(value):
        raise CloudflareINT01Denied()
    return value.lower()

def require_domain(value):
    if not isinstance(value,str) or not DOMAIN.fullmatch(value) or value!=value.lower():
        raise CloudflareINT01Denied()
    return value

def validate_money(value):
    if not isinstance(value,str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,9})\.[0-9]{2}",value):
        raise CloudflareINT01Denied()
    try:
        amount=Decimal(value)
    except InvalidOperation:
        raise CloudflareINT01Denied() from None
    if not amount.is_finite() or amount<=0:
        raise CloudflareINT01Denied()
    return value

def _require_result(reply):
    if not isinstance(reply,dict) or reply.get("success") is not True or reply.get("errors") not in ([],None):
        raise CloudflareINT01Denied()
    return reply.get("result")

def _check_domain(reply, domain):
    data=_require_result(reply)
    rows=data.get("domains") if isinstance(data,dict) else None
    if not isinstance(rows,list) or len(rows)!=1 or not isinstance(rows[0],dict):
        raise CloudflareINT01Denied()
    row=rows[0]
    if row.get("name")!=domain or type(row.get("registrable")) is not bool:
        raise CloudflareINT01Denied()
    if row["registrable"]:
        if row.get("tier")!="standard" or not isinstance(row.get("pricing"),dict):
            raise CloudflareINT01Denied()
        price=row["pricing"]
        if not re.fullmatch(r"[A-Z]{3}",str(price.get("currency",""))):
            raise CloudflareINT01Denied()
        register=validate_money(price.get("registration_cost"))
        renewal=validate_money(price.get("renewal_cost"))
        return {"name":domain,"registrable":True,"tier":"standard",
                "currency":price["currency"],"registration_cost":register,"renewal_cost":renewal}
    reason=row.get("reason")
    if reason not in ("extension_not_supported_via_api","extension_not_supported",
                      "extension_disallows_registration","domain_premium","domain_unavailable"):
        raise CloudflareINT01Denied()
    return {"name":domain,"registrable":False,"reason":reason}

def _registration(reply,domain):
    from django.utils.dateparse import parse_datetime

    data=_require_result(reply)
    if not isinstance(data,dict) or data.get("domain_name")!=domain:
        raise CloudflareINT01Denied()
    status=data.get("status")
    if status not in ("active","registration_pending","transfer_pending","expired","suspended",
                      "redemption_period","pending_delete"):
        raise CloudflareINT01Denied()
    result = {"domain_name": domain, "sandbox_status": status, "has_expiry": bool(data.get("expires_at"))}
    dates = {}
    for source, target in (("created_at", "registered_at"), ("expires_at", "expires_at")):
        value = data.get(source)
        try:
            parsed = parse_datetime(value) if isinstance(value, str) and len(value) <= 40 else None
        except ValueError:
            parsed = None
        if parsed is not None and parsed.utcoffset() is not None:
            dates[target] = parsed
    if len(dates) == 2 and dates["registered_at"] < dates["expires_at"]:
        result.update({key: value.isoformat() for key, value in dates.items()})
    return result

def _workflow(reply,domain):
    value=_require_result(reply)
    if (not isinstance(value, dict) or not isinstance(value.get("state"), str)
            or value["state"] not in ALLOWED_STATES or type(value.get("completed")) is not bool):
        raise CloudflareINT01Denied()
    context=value.get("context")
    if isinstance(context,dict) and context.get("domain_name") not in (None,domain):
        raise CloudflareINT01Denied()
    state=value["state"]
    if value["completed"] != (state in ("succeeded","failed")):
        raise CloudflareINT01Denied()
    return {"domain_name":domain,"state":state,"completed":value["completed"],
            "sandbox_only":True,"public_dns_created":False}

class FixedCloudflareTransport:
    """Fixed Cloudflare endpoint. No URL, redirect, proxy or host supplied by users."""
    def __init__(self,token,session=None):
        if not isinstance(token,str) or not 20<=len(token)<=512 or token!=token.strip() or any(ord(c)<33 or ord(c)>126 for c in token):
            raise CloudflareINT01Denied()
        self.token=token
        self.session=session or requests.Session()
        self.session.trust_env=False  # Do not follow proxy config or .netrc credentials.
        self.session.headers.clear()

    def __call__(self,method,path,body=None):
        if method not in ("GET","POST") or not isinstance(path,str) or not path.startswith("/"):
            raise CloudflareINT01Denied()
        # Network operations are defined solely in the adapter below; reject
        # generic paths and arbitrary request bodies even if called directly.
        if not re.fullmatch(r"/zones(?:/[a-f0-9]{32})?(?:/dns_records\?page=(?:[1-9]|10)&per_page=100)?|/accounts/[a-f0-9]{32}/registrar-sandbox/(?:domain-check|extensions/(?:com|net)|registrations(?:/[a-z0-9.-]+(?:/registration-status)?)?)|/accounts/[a-f0-9]{32}/registrar/(?:domain-check|extensions/(?:com|net)|registrations/[a-z0-9.-]+)",path):
            raise CloudflareINT01Denied()
        if "/registrar/registrations/" in path:
            if method!="GET":
                raise CloudflareINT01Denied()
            require_domain(path.rsplit("/",1)[1])
        is_register=path.endswith("/registrations")
        is_check=path.endswith("/domain-check")
        if method=="POST" and not (is_register or is_check):
            raise CloudflareINT01Denied()
        if method=="GET" and is_check:
            raise CloudflareINT01Denied()
        if method=="POST":
            registration_fields = {"domain_name", "years", "auto_renew", "privacy_mode"}
            allowed = ({"domains"},) if is_check else (registration_fields, registration_fields | {"contacts"})
            if not isinstance(body, dict) or set(body) not in allowed:
                raise CloudflareINT01Denied()
        elif body is not None:
            raise CloudflareINT01Denied()
        if method=="POST":
            if is_check:
                if (not isinstance(body.get("domains"),list)
                    or len(body["domains"])!=1):
                    raise CloudflareINT01Denied()
                require_domain(body["domains"][0])
            else:
                require_domain(body["domain_name"])
                if type(body["years"]) is not int or body["years"] not in (1,2,5,10) or body["auto_renew"] is not False or body["privacy_mode"]!="redaction":
                    raise CloudflareINT01Denied()
        headers={"Authorization":"Bearer "+self.token,"Accept":"application/json"}
        if method=="POST": headers["Content-Type"]="application/json"
        try:
            response=self.session.request(method,API_ORIGIN+path,headers=headers,
                json=body if method=="POST" else None,
                timeout=(3,8),allow_redirects=False,verify=True,stream=True)
            with response:
                if response.status_code not in (200,201,202):
                    raise CloudflareINT01Denied()
                if response.headers.get("content-length"):
                    try:
                        if int(response.headers["content-length"])>MAX_REPLY_BYTES:
                            raise CloudflareINT01Denied()
                    except ValueError:
                        raise CloudflareINT01Denied() from None
                data=bytearray()
                for chunk in response.iter_content(chunk_size=8192):
                    data.extend(chunk)
                    if len(data)>MAX_REPLY_BYTES:
                        raise CloudflareINT01Denied()
                return json.loads(bytes(data).decode("utf-8"))
        except (requests.RequestException,ValueError,UnicodeError) as exc:
            raise CloudflareINT01Denied() from exc

@dataclass
class CloudflareINT01:
    account_id: str
    transport: object

    def __post_init__(self):
        self.account_id=require_id(self.account_id)

    def _path(self,append):
        return f"/accounts/{self.account_id}/registrar-sandbox/{append}"

    def live_domain_check(self, domain):
        """Cloudflare Registrar beta's live price/availability check, NOT a purchase.

        A POST to domain-check is a read-only query; the transport permits no
        path ending in /registrar/registrations, including indirect callers.
        Only .com and .net are initially qualified; widen with vendor tests.
        """
        domain=require_domain(domain)
        data=self.transport("POST",f"/accounts/{self.account_id}/registrar/domain-check",
                            {"domains":[domain]})
        return _check_domain(data,domain)

    def live_registration_readback(self,domain):
        """Read a registration in this exact account; never infer customer ownership."""
        domain=require_domain(domain)
        result=_registration(self.transport("GET",f"/accounts/{self.account_id}/registrar/registrations/{domain}"),domain)
        state=result.pop("sandbox_status")
        if state=="active" and not ("registered_at" in result and "expires_at" in result):
            raise CloudflareINT01Denied()
        return {**result,"status":state,"environment":"live","read_only":True}

    def dns_readback(self,zone_id):
        """Exact zone ownership and complete bounded pages; never DNS writes.

        A single default Cloudflare list response can be only 20 records.
        Do not certify a zone using an incomplete/truncated result.
        """
        zone_id=require_id(zone_id)
        zone=_require_result(self.transport("GET",f"/zones/{zone_id}"))
        if (not isinstance(zone,dict) or zone.get("id")!=zone_id or
            not isinstance(zone.get("account"),dict) or
            zone["account"].get("id")!=self.account_id or
            zone.get("status")!="active"):
            raise CloudflareINT01Denied()
        rows=[]
        seen_ids=set()
        expected_count=None
        expected_pages=None
        for page in range(1,12):
            packet=self.transport("GET",
                f"/zones/{zone_id}/dns_records?page={page}&per_page={DNS_PAGE_SIZE}")
            chunk=_require_result(packet)
            info=packet.get("result_info") if isinstance(packet,dict) else None
            if not isinstance(chunk,list) or not isinstance(info,dict):
                raise CloudflareINT01Denied()
            total=info.get("total_count")
            pages=info.get("total_pages")
            if (type(total) is not int or not 0<=total<=MAX_DNS_RECORDS or
                type(pages) is not int or not 0<=pages<=10 or
                type(info.get("page")) is not int or info["page"]!=page or
                type(info.get("count")) is not int or info["count"]!=len(chunk) or
                type(info.get("per_page")) is not int or
                info["per_page"]!=DNS_PAGE_SIZE or len(chunk)>DNS_PAGE_SIZE):
                raise CloudflareINT01Denied()
            expected=max(1,(total+DNS_PAGE_SIZE-1)//DNS_PAGE_SIZE)
            if pages not in (expected,0 if total==0 else expected):
                raise CloudflareINT01Denied()
            if expected_count is None:
                expected_count,expected_pages=total,expected
            if total!=expected_count or expected!=expected_pages:
                raise CloudflareINT01Denied()
            for record in chunk:
                if (not isinstance(record,dict) or
                    not isinstance(record.get("id"),str) or
                    not HEX_ID.fullmatch(record["id"]) or
                    record["id"] in seen_ids or
                    not isinstance(record.get("name"),str) or
                    not isinstance(record.get("type"),str) or
                    not isinstance(record.get("content"),str)):
                    raise CloudflareINT01Denied()
                seen_ids.add(record["id"])
                rows.append((record["name"],record["type"],record["content"]))
            if page==expected_pages:
                if len(rows)!=expected_count:
                    raise CloudflareINT01Denied()
                digest=hashlib.sha256(json.dumps(rows,
                    separators=(",",":"),sort_keys=True).encode()).hexdigest()
                return {"zone_id":zone_id,"zone_verified":True,
                        "dns_record_count":len(rows),
                        "record_digest_sha256":digest,"side_effects":False}
        raise CloudflareINT01Denied()


    def dns_live_inventory(self, zone_id, expected_name):
        """Owner-scoped live DNS snapshot; only zone GET and paginated record GET.

        This endpoint is deliberately different from the INT-01 authentication
        digest: a customer may see records only after the DomainDNSBinding
        ownership/consent gate separately passes.
        """
        zone_id = require_id(zone_id)
        if (not isinstance(expected_name, str) or
                not re.fullmatch(r"(?=.{4,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}\Z", expected_name)):
            raise CloudflareINT01Denied()
        zone = _require_result(self.transport("GET", f"/zones/{zone_id}"))
        if (not isinstance(zone, dict) or zone.get("id") != zone_id or
                zone.get("name") != expected_name or zone.get("status") != "active" or
                not isinstance(zone.get("account"), dict) or
                zone["account"].get("id") != self.account_id):
            raise CloudflareINT01Denied()
        ns = zone.get("name_servers")
        if (not isinstance(ns, list) or not 2 <= len(ns) <= 10 or
                any(not isinstance(value, str) or
                    not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", value)
                    for value in ns) or len(set(ns)) != len(ns)):
            raise CloudflareINT01Denied()
        records = []
        seen = set()
        expected_total = None
        expected_pages = None
        for page in range(1, 12):
            packet = self.transport("GET",
                f"/zones/{zone_id}/dns_records?page={page}&per_page={DNS_PAGE_SIZE}")
            chunk = _require_result(packet)
            info = packet.get("result_info") if isinstance(packet, dict) else None
            if not isinstance(chunk, list) or not isinstance(info, dict):
                raise CloudflareINT01Denied()
            total, pages = info.get("total_count"), info.get("total_pages")
            if (type(total) is not int or not 0 <= total <= MAX_DNS_RECORDS or
                    type(pages) is not int or not 0 <= pages <= 10 or
                    type(info.get("page")) is not int or info["page"] != page or
                    type(info.get("count")) is not int or info["count"] != len(chunk) or
                    type(info.get("per_page")) is not int or
                    info["per_page"] != DNS_PAGE_SIZE or len(chunk) > DNS_PAGE_SIZE):
                raise CloudflareINT01Denied()
            expected = max(1, (total + DNS_PAGE_SIZE - 1) // DNS_PAGE_SIZE)
            if pages != (0 if total == 0 else expected) and pages != expected:
                raise CloudflareINT01Denied()
            if expected_total is None:
                expected_total, expected_pages = total, expected
            if total != expected_total or expected != expected_pages:
                raise CloudflareINT01Denied()
            for item in chunk:
                if not isinstance(item, dict):
                    raise CloudflareINT01Denied()
                record_id = item.get("id")
                name, kind, content = item.get("name"), item.get("type"), item.get("content")
                ttl, proxied, priority = item.get("ttl"), item.get("proxied"), item.get("priority")
                if (not isinstance(record_id, str) or not HEX_ID.fullmatch(record_id) or
                        record_id in seen or not isinstance(name, str) or
                        not (name == expected_name or name.endswith("." + expected_name)) or
                        len(name) > 253 or
                        not isinstance(kind, str) or not re.fullmatch(r"[A-Z]{1,16}", kind) or
                        not isinstance(content, str) or len(content) > 4096 or
                        type(ttl) is not int or ttl not in (1,) and not 30 <= ttl <= 86400 or
                        proxied is not None and type(proxied) is not bool or
                        priority is not None and (type(priority) is not int or
                                                  not 0 <= priority <= 65535)):
                    raise CloudflareINT01Denied()
                seen.add(record_id)
                records.append({
                    "id": record_id, "name": name, "type": kind,
                    "value": content, "ttl": ttl, "proxied": proxied,
                    "priority": priority,
                })
            if page == expected_pages:
                if len(records) != expected_total:
                    raise CloudflareINT01Denied()
                records.sort(key=lambda row: (row["name"], row["type"], row["id"]))
                digest = hashlib.sha256(json.dumps(records,
                    sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
                return {
                    "zone_name": expected_name,
                    "nameservers": sorted(ns),
                    "records": records,
                    "record_count": len(records),
                    "snapshot_sha256": digest,
                    "read_only": True,
                }
        raise CloudflareINT01Denied()

    def sandbox_readback(self):
        rows=_require_result(self.transport("GET",self._path("registrations")))
        if not isinstance(rows,list) or len(rows)>50:
            raise CloudflareINT01Denied()
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get("domain_name"),str):
                raise CloudflareINT01Denied()
        return {"sandbox_authenticated":True,"sandbox_registration_count_page":len(rows),
                "real_domain_created":False,"side_effects":False}

    def check(self,domain):
        domain=require_domain(domain)
        response=self.transport("POST",self._path("domain-check"),{"domains":[domain]})
        return _check_domain(response,domain)

    def extension(self,extension):
        if extension not in ("com","net"):
            raise CloudflareINT01Denied()
        data=_require_result(self.transport("GET",self._path("extensions/"+extension)))
        if not isinstance(data,dict) or "registration_schema" not in data:
            raise CloudflareINT01Denied()
        return {"extension":extension,"schema_received":True}

    def supported_registration_terms(self, extension, *, live=False):
        """Strictly interpret explicit supplier schema bounds; never guess terms."""
        if extension not in ("com", "net"):
            raise CloudflareINT01Denied()
        path = f"/accounts/{self.account_id}/registrar/extensions/{extension}" if live else self._path("extensions/" + extension)
        data = _require_result(self.transport("GET", path))
        if (not isinstance(data, dict) or not isinstance(data.get("metadata"), dict)
                or data["metadata"].get("name") != extension or data["metadata"].get("tld") != extension):
            raise CloudflareINT01Denied()
        schema = data.get("registration_schema")
        properties = schema.get("properties") if isinstance(schema, dict) else None
        field = properties.get("years") if isinstance(properties, dict) else None
        if not isinstance(field, dict):
            return []
        periods = (1,2,3,5,10) if live else (1,2,5,10)
        allowed = field.get("enum")
        if isinstance(allowed, list) and all(type(x) is int for x in allowed):
            return [n for n in periods if n in allowed]
        minimum, maximum = field.get("minimum"), field.get("maximum")
        if type(minimum) is int and type(maximum) is int and 1 <= minimum <= maximum <= 10:
            return [n for n in periods if minimum <= n <= maximum]
        return []

    def get_registration(self,domain):
        domain=require_domain(domain)
        return _registration(self.transport("GET",self._path("registrations/"+domain)),domain)

    def pilot_registration_status(self, domain):
        domain = require_domain(domain)
        return _workflow(self.transport("GET", self._path(
            f"registrations/{domain}/registration-status")), domain)

    def submit_pilot_registration(self, order, contact):
        from payments.domain_pilot_scope import PILOT, pilot_gateway_allowed
        from payments.models import PaymentIntent

        snapshot = order.metadata.get(PILOT, {})
        domain = require_domain(snapshot.get("domain"))
        payment = PaymentIntent.objects.filter(
            invoice__order=order, invoice__status="void", status="completed",
            reference=snapshot.get("payment_reference"), gateway__code="paystack",
        ).select_related("gateway", "invoice__client").first()
        if (snapshot.get("state") != "registration_uncertain"
                or snapshot.get("sandbox_submission_reserved") is not True
                or not payment or not pilot_gateway_allowed(payment.gateway, payment.invoice)):
            raise CloudflareINT01Denied()
        years = snapshot.get("years", 1)
        if type(years) is not int or years not in (1, 2, 5, 10):
            raise CloudflareINT01Denied()
        if years != 1:
            lines = list(order.items.filter(item_type="domain", domain_name=domain)[:2])
            if (len(lines) != 1 or lines[0].months != years * 12 or lines[0].subtotal != payment.amount
                    or years not in self.supported_registration_terms(domain.rsplit(".", 1)[1])):
                raise CloudflareINT01Denied()
        return self._submit_reserved_registration(domain, contact, years=years)

    def submit_cart_registration(self, line, contact):
        from payments.domain_pilot_scope import CART, pilot_gateway_allowed
        from payments.models import PaymentIntent

        snapshot = line.config.get(CART, {})
        domain = require_domain(snapshot.get("domain"))
        cart = line.order.metadata.get(CART, {})
        payment = PaymentIntent.objects.filter(
            invoice__order=line.order, invoice__status="void", status="completed",
            reference=cart.get("payment_reference"), gateway__code="paystack",
        ).select_related("gateway", "invoice__client").first()
        if (line.item_type != "domain" or line.domain_name != domain or domain not in cart.get("domains", [])
                or snapshot.get("state") != "registration_uncertain" or not payment
                or not pilot_gateway_allowed(payment.gateway, payment.invoice)):
            raise CloudflareINT01Denied()
        return self._submit_reserved_registration(domain, contact)

    def _submit_reserved_registration(self, domain, contact, *, years=1):
        registration = self.transport("POST", self._path("registrations"), {
            "domain_name": domain, "years": years, "auto_renew": False,
            "privacy_mode": "redaction", "contacts": {"registrant": contact},
        })
        return _workflow(registration, domain)

    def simulate_registration(self,domain,*,operator_approved=False):
        """Only sandbox POST. Explicit approval; one attempt, NEVER automatic retry.

        A timeout/202 leaves outcome uncertain: operator must reconcile via
        GET before any further POST. Sandbox does not create real domains/DNS.
        """
        domain=require_domain(domain)
        if (operator_approved is not True or
            os.environ.get("INT01_CLOUDFLARE_SANDBOX_WRITES_ENABLED")!="true" or
            os.environ.get("VERCEL")=="1"):
            raise CloudflareINT01Denied()
        available=self.check(domain)
        if not available["registrable"]:
            raise CloudflareINT01Denied()
        self.extension(domain.rsplit(".",1)[1])
        result=self.transport("POST",self._path("registrations"),{
            "domain_name":domain,"years":1,"auto_renew":False,"privacy_mode":"redaction"})
        outcome=_workflow(result,domain)
        if outcome["state"]=="succeeded":
            # A successful workflow is not enough; verify the resource exists.
            confirmation=self.get_registration(domain)
            if confirmation["sandbox_status"]!="active":
                raise CloudflareINT01Denied()
            return {**outcome,"confirmation":confirmation}
        return outcome

def from_operator_environment(scope):
    if scope not in ("dns","sandbox"):
        raise CloudflareINT01Denied()
    account=os.getenv("INT01_CLOUDFLARE_ACCOUNT_ID","")
    token=os.getenv("INT01_CLOUDFLARE_DNS_TOKEN" if scope=="dns" else "INT01_CLOUDFLARE_SANDBOX_TOKEN","")
    return CloudflareINT01(account,FixedCloudflareTransport(token))
