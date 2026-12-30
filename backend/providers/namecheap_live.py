"""Standard one-year Namecheap account operations.

Use the fixed live origin, bounded XML and exact resource identifiers. Chargeable
calls are made only by the existing paid, durable reservation workflows.
"""
from datetime import datetime, timezone
from decimal import Decimal
import ipaddress
import re

import requests
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError
from django.views.decorators.debug import sensitive_variables

from .connection_verification import ProviderReadbackFailed
from .extra_registrar_readback import NAMECHEAP, _amount, _xml, namecheap_price_inventory
from .registrar_names import require_standard_domain
from .resellerclub_live import nameservers

TLDS = ("com", "net", "org", "info", "biz")
# Namecheap's published mandatory annual ICANN fee; the availability API can
# return zero for ordinary names. Reserve at least this amount conservatively.
ICANN_FLOOR = Decimal("0.20")


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value):
        raise ProviderReadbackFailed()
    return value


def _contact(contact):
    postal = contact["postal_info"]
    address = postal["address"]
    pieces = postal["name"].split(maxsplit=1)
    if len(pieces) != 2:
        raise ProviderReadbackFailed()
    fields = {
        "FirstName": pieces[0], "LastName": pieces[1], "Address1": address["street"],
        "City": address["city"], "StateProvince": address["state"],
        "PostalCode": address["postal_code"], "Country": address["country_code"],
        "Phone": contact["phone"], "EmailAddress": contact["email"],
    }
    if any(not isinstance(v, str) or not 1 <= len(v) <= (255 if k in
           ("FirstName", "LastName", "Address1", "EmailAddress") else 50)
           or any(ord(ch) < 32 for ch in v) for k, v in fields.items()):
        raise ProviderReadbackFailed()
    return fields


def validate_contact(contact):
    _contact(contact)


def _date(value):
    return datetime.strptime(value, "%m/%d/%Y").replace(tzinfo=timezone.utc)


def _normalize(value):
    return " ".join(value.split()).casefold()


class Namecheap:
    @sensitive_variables("secret")
    def __init__(self, public, secret, *, session_factory=None):
        user = public["api_username"]
        ip = ipaddress.IPv4Address(public["client_ip"])
        if (not ip.is_global or not re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", user)
                or not isinstance(secret, str) or not 12 <= len(secret) <= 4096):
            raise ProviderReadbackFailed()
        self.public, self.secret, self.user, self.ip = public, secret, user, str(ip)
        self.session_factory = session_factory or requests.Session

    @sensitive_variables("params", "session", "response", "root", "fields")
    def _call(self, command, result, fields=None):
        params = {"ApiUser": self.user, "UserName": self.user, "ApiKey": self.secret,
                  "ClientIp": self.ip, "Command": command, **(fields or {})}
        session = self.session_factory()
        session.trust_env = False
        session.headers.clear()
        try:
            # Do not place secrets or registrant data in the request URL.
            with session.post(NAMECHEAP["live"], data=params, timeout=(4, 45),
                              verify=True, allow_redirects=False, stream=True) as response:
                root = _xml(response)
            ns = "{http://api.namecheap.com/xml.response}" if root.tag.startswith("{") else ""
            if root.tag != ns+"ApiResponse" or root.get("Status") != "OK" or root.findall(ns+"Errors/"+ns+"Error"):
                raise ProviderReadbackFailed()
            nodes = root.findall(ns+"CommandResponse")
            if len(nodes) != 1 or nodes[0].get("Type", "").lower() != command.lower():
                raise ProviderReadbackFailed()
            matches = nodes[0].findall(ns+result)
            if len(matches) != 1:
                raise ProviderReadbackFailed()
            return matches[0], ns, nodes[0]
        except (requests.RequestException, DefusedXmlException, ParseError, ValueError, TypeError, KeyError):
            raise ProviderReadbackFailed() from None
        finally:
            session.close()

    def balance(self, currency):
        result, _, _ = self._call("namecheap.users.getBalances", "UserGetBalancesResult")
        if result.get("Currency") != currency:
            raise ProviderReadbackFailed()
        return _amount(result.get("AvailableBalance"))

    def live_domain_check(self, name):
        require_standard_domain(name, "namecheap")
        result, _, _ = self._call("namecheap.domains.check", "DomainCheckResult", {"DomainList": name})
        if result.get("Domain") != name or result.get("ErrorNo") != "0" or result.get("Available") not in ("true", "false"):
            raise ProviderReadbackFailed()
        if result.get("Available") == "false":
            return {"name": name, "registrable": False}
        if result.get("IsPremiumName") != "false" or _amount(result.get("EapFee")) != 0:
            return {"name": name, "registrable": False}
        prices = namecheap_price_inventory(self.public, self.secret, "."+name.rsplit(".", 1)[1],
                                           session_factory=self.session_factory)
        if prices["currency"] != "USD":
            raise ProviderReadbackFailed()
        fee = max(ICANN_FLOOR, _amount(result.get("IcannFee")))
        return {"name": name, "registrable": True, "currency": "USD",
                **{k: str(Decimal(prices[k])+fee) for k in ("registration_cost", "renewal_cost")}}

    def _list(self, name):
        require_standard_domain(name, "namecheap")
        result, ns, command = self._call("namecheap.domains.getList", "DomainGetListResult",
                                        {"ListType": "ALL", "SearchTerm": name, "Page": "1", "PageSize": "100"})
        paging = command.find(ns+"Paging")
        rows = result.findall(ns+"Domain")
        if (paging is None or paging.findtext(ns+"CurrentPage") != "1"
                or not re.fullmatch(r"\d{1,3}", paging.findtext(ns+"TotalItems") or "")
                or int(paging.findtext(ns+"TotalItems")) != len(rows) or len(rows)>100):
            raise ProviderReadbackFailed()
        matches = [r for r in rows if r.get("Name", "").lower() == name]
        if len(matches) > 1:
            raise ProviderReadbackFailed()
        return matches[0] if matches else None

    def absent(self, name):
        return self._list(name) is None

    @sensitive_variables("contact", "fields", "expected")
    def register(self, name, contact, delegation, limit):
        require_standard_domain(name, "namecheap")
        expected = _contact(contact)
        fields = {"DomainName": name, "Years": "1", "Nameservers": ",".join(nameservers(delegation)),
                  "AddFreeWhoisguard": "yes", "WGEnabled": "yes", "IsPremiumDomain": "false"}
        for role in ("Registrant", "Tech", "Admin", "AuxBilling"):
            fields.update({role+k: v for k, v in expected.items()})
        result, _, _ = self._call("namecheap.domains.create", "DomainCreateResult", fields)
        if (result.get("Domain") != name or result.get("Registered") != "true"
                or result.get("NonRealTimeDomain") != "false"):
            raise ProviderReadbackFailed()
        charge = _amount(result.get("ChargedAmount"))
        if not 0 < charge <= Decimal(limit):
            raise ProviderReadbackFailed()
        return {"domain_id": _id(result.get("DomainID")), "order_id": _id(result.get("OrderID")),
                "transaction_id": _id(result.get("TransactionID")), "charged_amount": str(charge)}

    @sensitive_variables("contact", "expected", "contacts", "registrant")
    def domain_details(self, name, provider_id, contact):
        row = self._list(name)
        if (row is None or _id(row.get("ID")) != provider_id or row.get("User") != self.user
                or row.get("IsPremium") != "false" or row.get("AutoRenew") != "false"
                or row.get("IsExpired") not in ("true", "false")):
            raise ProviderReadbackFailed()
        contacts, ns, _ = self._call("namecheap.domains.getContacts", "DomainContactsResult", {"DomainName": name})
        if contacts.get("Domain") != name or contacts.get("domainnameid") != provider_id:
            raise ProviderReadbackFailed()
        registrant = contacts.find(ns+"Registrant")
        expected = _contact(contact)
        if registrant is None or any(_normalize(registrant.findtext(ns+k) or "") != _normalize(v)
                                     for k, v in expected.items()):
            raise ProviderReadbackFailed()
        sld, tld = name.split(".")
        dns, ns, _ = self._call("namecheap.domains.dns.getList", "DomainDNSGetListResult", {"SLD": sld, "TLD": tld})
        if dns.get("Domain") != name:
            raise ProviderReadbackFailed()
        delegation = nameservers([(n.text or "").lower().rstrip(".") for n in dns.findall(ns+"Nameserver")])
        return {"domain_name": name, "registered_at": _date(row.get("Created")).isoformat(),
                "expires_at": _date(row.get("Expires")).isoformat(),
                "status": "Active" if row.get("IsExpired") == "false" else "Expired",
                "registrant_email": contact["email"], "registrant_verification": "supplier_confirmation_required",
                "auto_renew": False, "premium": False, "nameservers": delegation}

    def renew(self, name, provider_id, limit):
        require_standard_domain(name, "namecheap")
        result, _, _ = self._call("namecheap.domains.renew", "DomainRenewResult", {"DomainName": name, "Years": "1"})
        if (result.get("DomainName") != name or result.get("DomainID") != provider_id
                or result.get("Renew") != "true" or not 0 < _amount(result.get("ChargedAmount")) <= Decimal(limit)):
            raise ProviderReadbackFailed()
        return {"order_id": _id(result.get("OrderID")), "transaction_id": _id(result.get("TransactionID")),
                "charged_amount": result.get("ChargedAmount")}

    def change_nameservers(self, name, delegation):
        require_standard_domain(name, "namecheap")
        sld, tld = name.split(".")
        result, _, _ = self._call("namecheap.domains.dns.setCustom", "DomainDNSSetCustomResult",
                                  {"SLD": sld, "TLD": tld, "Nameservers": ",".join(nameservers(delegation))})
        if result.get("Domain") != name or result.get("Updated") != "true":
            raise ProviderReadbackFailed()
