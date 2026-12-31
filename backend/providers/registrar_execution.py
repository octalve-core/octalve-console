"""Commercial adapters for ordinary one-year .com and .net transactions.

Order acceptance is not evidence of ownership. The worker separately verifies the
customer contact, paid term, delegation and supplier renewal setting.
"""
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
import requests
from django.views.decorators.debug import sensitive_variables
from .connection_verification import ProviderReadbackFailed
from .modern_registrar_inventory import SPACESHIP, DYNADOT, price_inventory, dynadot_balances
from .registrar_names import require_standard_domain
from .resellerclub_live import nameservers

ADAPTERS = ("spaceship", "dynadot", "opensrs")
TLDS = ("com", "net")


def check(condition):
    if not condition:
        raise ProviderReadbackFailed()


def standard(name):
    require_standard_domain(name)
    check(name.split(".")[-1] in TLDS)
    return name


def identifier(value):
    check(type(value) in (str, int) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", str(value)))
    return str(value)


def contact_fields(contact):
    postal = contact["postal_info"]
    parts = postal["name"].strip().split(None, 1)
    a = postal["address"]
    check(len(parts) == 2 and all(1 <= len(s) <= 32 for s in parts)
          and len(a["postal_code"]) <= 16 and len(a["street"]) <= 64
          and len(contact["phone"]) <= 17 and len(contact["email"]) <= 128)
    return parts[0], parts[1], a


def validate_request(adapter, contact, code=None):
    first, last, a = contact_fields(contact)
    if adapter == "spaceship":
        check(all(re.fullmatch(r"[A-Za-z][A-Za-z .'-]{0,30}[A-Za-z]", x)
                  for x in (first, last, a["city"], a["state"])))
        check(re.fullmatch(r"[0-9#&'()./:;A-Za-z ,\\-]+", a["street"]))
    if code is not None:
        check(isinstance(code, str) and re.fullmatch(r"[!-~]{1,50}", code))


@sensitive_variables()
def request(url, method, headers, *, params=None, data=None, asynchronous=False, absent=False):
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.request(method, url, params=params, headers=headers, json=data,
                    timeout=(4, 12), stream=True, allow_redirects=False, verify=True) as response:
                if absent and response.status_code == 404:
                    return None
                if asynchronous:
                    check(response.status_code == 202)
                    return identifier(response.headers["spaceship-async-operationid"])
                check(response.status_code in (200, 201, 204))
                buf = bytearray()
                for chunk in response.iter_content(8192):
                    buf.extend(chunk)
                    check(len(buf) <= 262144)
                body = json.loads(buf) if buf else {}
                check(isinstance(body, dict))
                return body
    except (requests.RequestException, KeyError, UnicodeError, ValueError, TypeError):
        raise ProviderReadbackFailed() from None


class Standard:
    def __init__(self, public, credentials):
        self.public, self.credentials = public, credentials

    def prices(self, name):
        return price_inventory(self.vendor, self.credentials, "." + standard(name).split(".")[-1])

    def live_domain_check(self, name):
        state = self.available(standard(name))
        if not state:
            return {"name": name, "registrable": False}
        return {"name": name, "registrable": True, **self.prices(name)}

    def standard_transfer(self, name):
        check(self.available(standard(name)) is False and self.external(name))
        prices = self.prices(name)
        check(Decimal(prices["transfer_cost"]) > 0)
        return {"name": name, "registrable": True, **prices}

    def purchase_allowed(self, currency, amount):
        return self.balance(currency) >= Decimal(amount)


class Spaceship(Standard):
    vendor = "spaceship"

    def call(self, path, method="GET", **kwargs):
        return request(SPACESHIP + path, method, {"X-API-Key": self.credentials["api_key"],
            "X-API-Secret": self.credentials["api_secret"], "Accept": "application/json"}, **kwargs)

    def available(self, name):
        row = self.call("/domains/" + standard(name) + "/available")
        check(row["domain"] == name and row["result"] in ("available", "taken", "unavailable")
              and not row.get("premiumPricing"))
        return row["result"] == "available"

    def external(self, name):
        return (self.call("/domains/" + standard(name), absent=True) is None
                and self.call("/domains/" + name + "/transfer", absent=True) is None)

    def purchase_allowed(self, currency, amount):
        # Spaceship exposes no API wallet balance. Never invent a balance.
        # Billing authority comes from the dedicated account approval.
        return currency in ("USD", "EUR", "GBP") and Decimal(amount) > 0

    @sensitive_variables()
    def submit(self, name, contact, delegation, code=None, *, consent=False):
        check(consent is True)
        validate_request(self.vendor, contact, code)
        first, last, a = contact_fields(contact)
        person = dict(firstName=first, lastName=last, email=contact["email"], phone=contact["phone"],
            address1=a["street"], city=a["city"], country=a["country_code"], stateProvince=a["state"],
            postalCode=a["postal_code"])
        contact_id = identifier(self.call("/contacts", "PUT", data=person)["contactId"])
        body = {"autoRenew": False, "contacts": dict.fromkeys(("registrant", "billing", "admin", "tech"), contact_id),
                "privacyProtection": {"level": "high", "userConsent": consent}}
        body.update({"authCode": code} if code else {"years": 1})
        path = "/domains/" + standard(name) + ("/transfer" if code else "")
        return {"id": self.call(path, "POST", data=body, asynchronous=True), "contact": contact_id}

    def complete(self, name, receipt, operation):
        row = self.call("/async-operations/" + identifier(receipt["id"]))
        return row["status"] == "success"

    def domain_details(self, name, provider_id, contact):
        row = self.call("/domains/" + standard(name))
        check(row["name"] == name and row["isPremium"] is False and row["autoRenew"] is False)
        cid = identifier(row["contacts"]["registrant"])
        check(cid == provider_id)
        person = self.call("/contacts/" + cid)
        check(person["email"].casefold() == contact["email"].casefold())
        state = row["lifecycleStatus"]
        active = state == "registered" and not row.get("suspensions")
        return {"status": "Active" if active else "Expired" if state == "expired" else "Suspended",
                "registered_at": row["registrationDate"], "expires_at": row["expirationDate"],
                "registrant_verification": row["verificationStatus"], "registrant_email": contact["email"],
                "nameservers": nameservers(row["nameservers"]["hosts"]), "auto_renew": False, "premium": False}

    def change_nameservers(self, name, delegation):
        self.call("/domains/" + standard(name) + "/nameservers", "PUT",
                  data={"provider": "custom", "hosts": nameservers(delegation)})

    def renew(self, name, expiry):
        return {"id": self.call("/domains/" + standard(name) + "/renew", "POST", asynchronous=True,
            data={"years": 1, "currentExpirationDate": expiry.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")})}


def milliseconds(value):
    check(re.fullmatch(r"[0-9]{13}", str(value)))
    return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).isoformat()


class Dynadot(Standard):
    vendor = "dynadot"

    @sensitive_variables()
    def call(self, command, envelope, **fields):
        row = request(DYNADOT, "GET", {"Accept": "application/json", "Cache-Control": "no-store"},
                      params={"key": self.credentials["api_key"], "command": command, **fields})[envelope + "Response"]
        check(str(row["ResponseCode"]) == "0")
        if command != "search":
            check(row["Status"] == "success" or command == "transfer" and row["Status"] == "order created")
        return row

    def balance(self, currency):
        return Decimal(dynadot_balances(self.credentials)[currency])

    def available(self, name):
        rows = self.call("search", "Search", domain0=standard(name), show_price=1, currency="USD")["SearchResults"]
        check(len(rows) == 1 and rows[0]["DomainName"] == name and rows[0]["Available"] in ("yes", "no"))
        check(not rows[0].get("Premium") and "premium" not in str(rows[0]).lower())
        if rows[0]["Available"] == "no":
            return False
        price = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?) in USD", rows[0]["Price"])
        check(price and Decimal(price[1]) > 0)
        self._price = Decimal(price[1])
        return True

    def live_domain_check(self, name):
        proof = super().live_domain_check(name)
        if proof["registrable"]:
            check(proof["currency"] == "USD" and self._price <= Decimal(proof["registration_cost"]))
        return proof

    def external(self, name):
        # Only a specific account-negative response qualifies. API failures are not evidence of absence.
        row = request(DYNADOT, "GET", {"Accept": "application/json"},
            params={"key": self.credentials["api_key"], "command": "domain_info", "domain": standard(name)})["DomainInfoResponse"]
        return (str(row["ResponseCode"]) == "-1" and str(row.get("Error", "")).lower().strip(".") in
                ("domain not found", "domain is not in your account", "domain not in account"))

    @sensitive_variables()
    def submit(self, name, contact, delegation, code=None):
        validate_request(self.vendor, contact, code)
        first, last, a = contact_fields(contact)
        country, number = contact["phone"][1:].split(".")
        person = self.call("create_contact", "CreateContact", name=first+" "+last, email=contact["email"],
            phonecc=country, phonenum=number, address1=a["street"], city=a["city"], state=a["state"],
            zip=a["postal_code"], country=a["country_code"])
        cid = identifier(person["CreateContactContent"]["ContactId"])
        contacts = dict.fromkeys(("registrant_contact", "admin_contact", "technical_contact", "billing_contact"), cid)
        if code:
            order = self.call("transfer", "Transfer", domain=standard(name), auth=code, currency="USD", **contacts)
            remote = identifier(order["OrderId"])
        else:
            order = self.call("register", "Register", domain=standard(name), duration=1, currency="USD", **contacts)
            remote = identifier(order["Expiration"])
        check(order["DomainName"] == name)
        return {"id": remote, "contact": cid}

    def complete(self, name, receipt, operation):
        if operation == "transfer":
            order = self.call("get_order_status", "GetOrderStatus", order_id=identifier(receipt["id"]))["OrderStatus"]
            check(str(order["OrderId"]) == receipt["id"] and len(order["ItemList"]) == 1)
            item = order["ItemList"][0]
            return (order["OrderStatus"] == "Completed" and item["ItemStatus"] == "Completed"
                    and item["ItemName"] == name and "transfer" in item["ItemTypeName"].lower()
                    and "away" not in item["ItemTypeName"].lower())
        return True

    def domain_details(self, name, provider_id, contact):
        row = self.call("domain_info", "DomainInfo", domain=standard(name))["DomainInfo"]
        cid = identifier(row["Whois"]["Registrant"]["ContactId"])
        check(row["Name"] == name and cid == provider_id and row["RenewOption"] in ("no renew option", "do not renew"))
        check(self.call("get_contact", "GetContact", contact_id=cid)["GetContact"]["Email"].casefold() == contact["email"].casefold())
        servers = self.call("get_ns", "GetNs", domain=name)["NsContent"]
        hosts = [v for k, v in servers.items() if re.fullmatch(r"Host\d+", k)]
        active = row["Status"] == "active" and row["Hold"] == row["Disabled"] == "no"
        return {"status": "Active" if active else "Expired" if row["Status"] == "expired" else "Suspended",
                "registered_at": milliseconds(row["Registration"]), "expires_at": milliseconds(row["Expiration"]),
                "registrant_verification": "verified" if row["RegistrantUnverified"] == "no" else "pending",
                "registrant_email": contact["email"], "auto_renew": False, "premium": False,
                "nameservers": nameservers(hosts) if hosts else []}

    def change_nameservers(self, name, delegation):
        self.call("set_ns", "SetNs", domain=standard(name),
                  **{"ns"+str(i): host for i, host in enumerate(nameservers(delegation))})

    def renew(self, name, expiry):
        row = self.call("renew", "Renew", domain=standard(name), duration=1, currency="USD")
        check(row["DomainName"] == name)
        return {"id": identifier(row["Expiration"])}


def adapter(row, credentials):
    from .opensrs_execution import OpenSRS
    return {"opensrs": OpenSRS, "dynadot": Dynadot, "spaceship": Spaceship}[row.adapter_key](row.public_settings, credentials)
