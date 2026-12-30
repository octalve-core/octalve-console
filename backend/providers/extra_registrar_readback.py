"""Read-only supplier account verification. Never creates or changes a domain."""
from decimal import Decimal, InvalidOperation
import hashlib
import ipaddress
import re

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError, Element, SubElement, tostring
import requests
from django.views.decorators.debug import sensitive_variables
from .connection_verification import ProviderReadbackFailed

MAX_BYTES = 65536
NAMECHEAP = {
    "live": "https://api.namecheap.com/xml.response",
    "test": "https://api.sandbox.namecheap.com/xml.response",
}
OPENSRS = {
    "live": "https://rr-n1-tor.opensrs.net:55443/",
    "test": "https://horizon.opensrs.net:55443/",
}
BALANCE_COMMAND = b'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE OPS_envelope SYSTEM "ops.dtd">
<OPS_envelope><header><version>0.9</version></header><body><data_block><dt_assoc>
<item key="protocol">XCP</item><item key="action">GET_BALANCE</item>
<item key="object">DOMAIN</item>
</dt_assoc></data_block></body></OPS_envelope>'''


def _amount(value):
    if not isinstance(value, str) or not re.fullmatch(r"-?\d{1,16}(?:\.\d{1,8})?", value):
        raise ProviderReadbackFailed()
    return Decimal(value)


def _xml(response, limit=MAX_BYTES):
    if response.status_code != 200:
        raise ProviderReadbackFailed()
    length = response.headers.get("Content-Length", "")
    if length and (not str(length).isdigit() or int(length) > limit):
        raise ProviderReadbackFailed()
    body = bytearray()
    for chunk in response.iter_content(chunk_size=4096):
        body.extend(chunk)
        if len(body) > limit:
            raise ProviderReadbackFailed()
    return ElementTree.fromstring(body, forbid_entities=True, forbid_external=True)


def _namecheap(root):
    # Namecheap may return its API namespace or an unqualified envelope.
    ns = "{http://api.namecheap.com/xml.response}" if root.tag.startswith("{") else ""
    if root.tag != ns + "ApiResponse" or root.get("Status") != "OK":
        raise ProviderReadbackFailed()
    command = root.find(ns + "CommandResponse")
    if command is None or command.get("Type") != "namecheap.users.getBalances":
        raise ProviderReadbackFailed()
    balance = command.find(ns + "UserGetBalancesResult")
    if balance is None or not re.fullmatch(r"[A-Z]{3}", balance.get("Currency", "")):
        raise ProviderReadbackFailed()
    return _amount(balance.get("AvailableBalance")) > 0


def _items(node):
    if node is None:
        raise ProviderReadbackFailed()
    result = {}
    for item in node.findall("item"):
        key = item.get("key")
        if not key or key in result:
            raise ProviderReadbackFailed()
        result[key] = item
    return result


def _opensrs_attributes(root):
    if root.tag != "OPS_envelope":
        raise ProviderReadbackFailed()
    items = _items(root.find("./body/data_block/dt_assoc"))
    if (items["is_success"].text != "1" or items["response_code"].text != "200"
            or (items["object"].text or "").lower() != "domain"
            or (items["action"].text or "").lower() != "reply"):
        raise ProviderReadbackFailed()
    return _items(items["attributes"].find("dt_assoc"))


def _opensrs(root):
    attributes = _opensrs_attributes(root)
    return _amount(attributes["balance"].text) > _amount(attributes["hold_balance"].text)


@sensitive_variables("secret", "key", "signature")
def _opensrs_headers(user, secret, payload):
    if (not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", user)
            or not isinstance(secret, str) or not 12 <= len(secret) <= 4096):
        raise ProviderReadbackFailed()
    key = secret.encode("utf-8")
    signature = hashlib.md5(hashlib.md5(payload + key).hexdigest().encode() + key).hexdigest()
    return {"Content-Type": "text/xml", "X-Username": user, "X-Signature": signature}


def _opensrs_price_command(domain, operation):
    # Fixed read-only XCP command; serializer escapes all data.
    root = Element("OPS_envelope")
    SubElement(SubElement(root, "header"), "version").text = "0.9"
    assoc = SubElement(SubElement(SubElement(root, "body"), "data_block"), "dt_assoc")
    for key, value in (("protocol", "XCP"), ("action", "GET_PRICE"), ("object", "DOMAIN")):
        SubElement(assoc, "item", key=key).text = value
    attributes = SubElement(SubElement(assoc, "item", key="attributes"), "dt_assoc")
    for key, value in (("domain", domain), ("period", "1"), ("reg_type", operation)):
        SubElement(attributes, "item", key=key).text = value
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE OPS_envelope SYSTEM "ops.dtd">\n' + tostring(root, encoding="utf-8")


@sensitive_variables("secret", "session", "response", "headers", "root")
def opensrs_price_inventory(public, secret, domain, *, session_factory=None):
    """Read exact one-year account prices; never submit a domain order.

    OpenSRS bills reseller accounts in USD (payment terms). GET_PRICE is not
    availability or execution evidence; only the merchant draft may use it.
    """
    if not isinstance(domain, str) or len(domain) > 253 or not re.fullmatch(
            r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.[a-z]{2,63}", domain):
        raise ProviderReadbackFailed()
    session = (session_factory or requests.Session)()
    session.trust_env = False
    session.headers.clear()
    prices = {"currency": "USD"}
    try:
        for operation, wire in (("registration", "new"), ("renewal", "renewal"), ("transfer", "transfer")):
            payload = _opensrs_price_command(domain, wire)
            headers = _opensrs_headers(public["reseller_username"], secret, payload)
            with session.post(OPENSRS["live"], data=payload, headers=headers, timeout=(3, 8),
                              verify=True, allow_redirects=False, stream=True) as response:
                root = _xml(response)
            # A supplier can reject an unsupported transfer; preserve evidenced
            # registration and renewal rather than inventing its transfer price.
            try:
                attrs = _opensrs_attributes(root)
            except (ProviderReadbackFailed, KeyError):
                if operation == "transfer":
                    continue
                raise
            if "is_registry_premium" in attrs or "registry_premium_group" in attrs:
                raise ProviderReadbackFailed()
            amount = _amount(attrs["price"].text)
            if amount <= 0:
                raise ProviderReadbackFailed()
            prices[operation + "_cost"] = str(amount)
        return prices
    except (requests.RequestException, ValueError, TypeError, KeyError, InvalidOperation, DefusedXmlException, ParseError):
        raise ProviderReadbackFailed() from None
    finally:
        session.close()


@sensitive_variables("secret", "session", "response", "root", "headers", "params", "signature")
def verify_registrar_access(adapter, public, secret, environment, *, session_factory=None):
    if environment not in NAMECHEAP or not isinstance(secret, str) or not 12 <= len(secret) <= 4096:
        raise ProviderReadbackFailed()
    session = (session_factory or requests.Session)()
    session.trust_env = False
    session.headers.clear()
    options = dict(timeout=(3, 8), verify=True, allow_redirects=False, stream=True)
    try:
        if adapter == "namecheap":
            user = public["api_username"]
            ip = ipaddress.IPv4Address(public["client_ip"])
            if not ip.is_global or not re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", user):
                raise ProviderReadbackFailed()
            params = {"ApiUser": user, "UserName": user, "ApiKey": secret,
                      "ClientIp": str(ip), "Command": "namecheap.users.getBalances"}
            with session.get(NAMECHEAP[environment], params=params, **options) as response:
                funded = _namecheap(_xml(response))
        elif adapter == "opensrs":
            # OpenSRS mandates this legacy wire signature; vault encryption is unchanged.
            headers = _opensrs_headers(public["reseller_username"], secret, BALANCE_COMMAND)
            with session.post(OPENSRS[environment], data=BALANCE_COMMAND, headers=headers, **options) as response:
                funded = _opensrs(_xml(response))
        else:
            raise ProviderReadbackFailed()
        return {"authenticated": True, "read_only": True, "positive_available_balance": funded,
                "registration_enabled": False}
    except (requests.RequestException, ValueError, TypeError, KeyError, InvalidOperation, DefusedXmlException, ParseError):
        raise ProviderReadbackFailed() from None
    finally:
        session.close()


def _namecheap_price_table(root, tld, *, include_terms=False):
    """Parse only the requested product's exact one-year prices.

    Longer duration prices are not interpreted as totals without a qualified
    provider-specific duration contract. This inventory is never a live quote.
    """
    ns = "{http://api.namecheap.com/xml.response}" if root.tag.startswith("{") else ""
    if root.tag != ns + "ApiResponse" or root.get("Status") != "OK":
        raise ProviderReadbackFailed()
    command = root.find(ns + "CommandResponse")
    if command is None or command.get("Type") != "namecheap.users.getPricing":
        raise ProviderReadbackFailed()
    result = command.find(ns + "UserGetPricingResult")
    if result is None:
        raise ProviderReadbackFailed()
    operations = {"REGISTER": "registration", "RENEW": "renewal", "TRANSFER": "transfer"}
    prices, currencies, duration_prices = {}, set(), {}
    for product_type in result.findall(ns + "ProductType"):
        if product_type.get("Name") != "DOMAIN":
            continue
        for category in product_type.findall(ns + "ProductCategory"):
            op = operations.get(category.get("Name"))
            if not op:
                continue
            for product in category.findall(ns + "Product"):
                if product.get("Name", "").lower() != tld.lstrip("."):
                    continue
                for price in product.findall(ns + "Price"):
                    term = price.get("Duration")
                    if price.get("DurationType") != "YEAR":
                        continue
                    if term != "1":
                        if include_terms and op == "registration" and term in ("2", "3", "5", "10"):
                            currency = price.get("Currency", "")
                            amount = _amount(price.get("Price"))
                            if term in duration_prices or not re.fullmatch(r"[A-Z]{3}", currency) or amount <= 0:
                                raise ProviderReadbackFailed()
                            duration_prices[term] = (currency, amount)
                        continue
                    currency = price.get("Currency", "")
                    amount = _amount(price.get("Price"))
                    if op in prices or not re.fullmatch(r"[A-Z]{3}", currency) or amount <= 0:
                        raise ProviderReadbackFailed()
                    prices[op] = str(amount)
                    currencies.add(currency)
    if not {"registration", "renewal"} <= prices.keys() or len(currencies) != 1:
        raise ProviderReadbackFailed()
    currency = currencies.pop()
    output = {"currency": currency, **{op + "_cost": amount for op, amount in prices.items()}}
    if include_terms:
        # A price per year and a term total are not interchangeable: reserve
        # the conservative upper bound rather than underfund the supplier call.
        output["registration_term_costs"] = {
            term: str(max(amount * int(term), Decimal(prices["registration"]) +
                          Decimal(prices["renewal"]) * (int(term)-1)))
            for term, (unit, amount) in duration_prices.items() if unit == currency
        }
    return output


@sensitive_variables("secret", "session", "response", "params")
def namecheap_price_inventory(public, secret, tld=None, *, session_factory=None, include_terms=False):
    """Fixed live origin, standard extensions only, no domain mutation."""
    if tld is not None and (not isinstance(tld,str) or len(tld)>50 or not re.fullmatch(r"\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?){0,2}",tld)):
        raise ProviderReadbackFailed()
    session = (session_factory or requests.Session)()
    session.trust_env = False
    session.headers.clear()
    try:
        user = public["api_username"]
        ip = ipaddress.IPv4Address(public["client_ip"])
        if not ip.is_global or not re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", user) or not 12 <= len(secret) <= 4096:
            raise ProviderReadbackFailed()
        params = {"ApiUser": user, "UserName": user, "ApiKey": secret, "ClientIp": str(ip),
                  "Command": "namecheap.users.getPricing", "ProductType": "DOMAIN",
                  "ProductCategory": "DOMAINS"}
        if tld is not None:
            params["ProductName"] = tld[1:].upper()
        with session.get(NAMECHEAP["live"], params=params, timeout=(3, 8), verify=True,
                         allow_redirects=False, stream=True) as response:
            root = _xml(response, 4 * 1024 * 1024 if tld is None else MAX_BYTES)
            if tld is not None:
                return _namecheap_price_table(root, tld, include_terms=include_terms)
            # Native inventory is intentionally draft-only: a price does not
            # establish registry eligibility, availability, or execution capability.
            ns = "{http://api.namecheap.com/xml.response}" if root.tag.startswith("{") else ""
            names = set()
            for product in root.iter(ns+"Product"):
                name = "."+product.get("Name", "").lower()
                if len(name)<=50 and re.fullmatch(r"\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?){0,2}", name):
                    names.add(name)
            if not names or len(names)>2000:
                raise ProviderReadbackFailed()
            result = {}
            for name in sorted(names):
                try:
                    result[name] = _namecheap_price_table(root, name, include_terms=include_terms)
                except ProviderReadbackFailed:
                    continue
            if not result:
                raise ProviderReadbackFailed()
            return result
    except (requests.RequestException, ValueError, TypeError, KeyError, InvalidOperation, DefusedXmlException, ParseError):
        raise ProviderReadbackFailed() from None
    finally:
        session.close()

