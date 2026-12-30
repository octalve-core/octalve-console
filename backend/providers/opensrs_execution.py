"""OpenSRS XCP commands, exact order polling and separate resource proof."""
from datetime import datetime, timezone
from secrets import token_hex
from xml.etree.ElementTree import Element, SubElement, tostring, ParseError
from defusedxml.common import DefusedXmlException
import requests
from django.views.decorators.debug import sensitive_variables
from .extra_registrar_readback import OPENSRS, _opensrs_headers, _xml, _items, _amount, opensrs_price_inventory
from .registrar_execution import Standard, identifier, check, standard, contact_fields, nameservers, ProviderReadbackFailed


def encode(parent, value):
    if isinstance(value, (dict, list)):
        child = SubElement(parent, "dt_assoc" if isinstance(value, dict) else "dt_array")
        for key, item in (value.items() if isinstance(value, dict) else enumerate(value)):
            encode(SubElement(child, "item", key=str(key)), item)
    else:
        parent.text = str(value)


def decode(item, depth=0):
    check(depth < 12 and len(item) <= 1)
    if not len(item):
        return item.text or ""
    child = item[0]
    check(child.tag in ("dt_assoc", "dt_array"))
    return {key: decode(v, depth+1) for key, v in _items(child).items()}


def command(action, fields, domain=None):
    root = Element("OPS_envelope")
    SubElement(SubElement(root, "header"), "version").text = "0.9"
    envelope = {"protocol": "XCP", "action": action, "object": "DOMAIN"}
    if domain:
        envelope["domain"] = standard(domain)
    if fields:
        envelope["attributes"] = fields
    encode(SubElement(SubElement(root, "body"), "data_block"), envelope)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE OPS_envelope SYSTEM "ops.dtd">\n' + tostring(root, encoding="utf-8")


def servers(delegation):
    return [{"name": name, "sortorder": i} for i, name in enumerate(nameservers(delegation), 1)]


def date(value):
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).isoformat()


class OpenSRS(Standard):
    vendor = "opensrs"

    @sensitive_variables()
    def call(self, action, fields=None, *, domain=None, codes=("200",)):
        try:
            body = command(action, fields, domain)
            headers = _opensrs_headers(self.public["reseller_username"], self.credentials["api_key"], body)
            with requests.Session() as session:
                session.trust_env = False
                with session.post(OPENSRS["live"], data=body, headers=headers, timeout=(4, 14),
                                  verify=True, allow_redirects=False, stream=True) as response:
                    xml = _xml(response)
            check(xml.tag == "OPS_envelope")
            result = decode(xml.find("./body/data_block"))
            check(result["action"].lower() == "reply" and result["object"].lower() == "domain"
                  and result["is_success"] == "1" and result["response_code"] in codes)
            return result.get("attributes", {})
        except (requests.RequestException, KeyError, TypeError, ValueError, AttributeError, DefusedXmlException, ParseError):
            raise ProviderReadbackFailed() from None

    def balance(self, currency):
        check(currency == "USD")
        values = self.call("GET_BALANCE")
        return _amount(values["balance"]) - _amount(values["hold_balance"])

    def prices(self, name):
        return opensrs_price_inventory(self.public, self.credentials["api_key"], standard(name))

    def available(self, name):
        attrs = self.call("LOOKUP", {"domain": standard(name)}, codes=("210", "211"))
        check(attrs["status"] in ("available", "taken") and "premium" not in str(attrs).lower())
        return attrs["status"] == "available"

    def external(self, name):
        # The transfer submission requires an EPP code. Never start one on a
        # domain already associated with an Octalve order or a premium name.
        return "transfer_cost" in self.prices(name)

    @sensitive_variables()
    def submit(self, name, contact, delegation, code=None):
        first, last, a = contact_fields(contact)
        person = dict(first_name=first, last_name=last, org_name=first+" "+last, email=contact["email"],
                      phone=contact["phone"], address1=a["street"], city=a["city"], country=a["country_code"],
                      state=a["state"], postal_code=a["postal_code"])
        fields = dict(domain=standard(name), handle="process", reg_type="transfer" if code else "new",
            reg_username="oc"+token_hex(8), reg_password="Oc9"+token_hex(8), auto_renew=0,
            contact_set=dict.fromkeys(("owner", "admin", "tech", "billing"), person),
            custom_nameservers=1, nameserver_list=servers(delegation))
        fields.update({"auth_info": code} if code else {"period": 1})
        result = self.call("SW_REGISTER", fields, codes=("200", "250"))
        return {"id": identifier(result["id"]), "contact": name}

    def complete(self, name, receipt, operation):
        order = self.call("GET_ORDER_INFO", {"order_id": identifier(receipt["id"])})["field_hash"]
        check(order["domain"] == standard(name) and order["id"] == receipt["id"]
              and order["reg_type"] == {"transfer": "transfer", "register": "new", "renew": "renewal"}[operation])
        return order["status"] == "completed"

    def domain_details(self, name, provider_id, contact):
        check(name == provider_id)
        data = self.call("GET", {"type": "all_info"}, domain=standard(name))
        owner = data["contact_set"]["owner"]
        check(owner["email"].casefold() == contact["email"].casefold() and data["auto_renew"] == "0"
              and data["sponsoring_rsp"] == "1")
        expiration = date(data["registry_expiredate"])
        state = "Active" if owner["status"] == "active" else "Suspended"
        if datetime.fromisoformat(expiration) <= datetime.now(timezone.utc):
            state = "Expired"
        return {"registered_at": date(data["registry_createdate"]), "expires_at": expiration, "status": state,
                "auto_renew": False, "premium": False, "registrant_email": contact["email"],
                "registrant_verification": "supplier_confirmation_required",
                "nameservers": nameservers([item["name"] for item in data["nameserver_list"].values()])}

    def change_nameservers(self, name, delegation):
        self.call("MODIFY", {"data": "nameserver", "domain": standard(name), "affect_domains": 0,
                             "nameserver_list": servers(delegation)}, domain=name)

    def renew(self, name, expiry):
        result = self.call("RENEW", {"domain": standard(name), "handle": "process", "auto_renew": 0,
            "currentexpirationyear": str(expiry.year), "period": 1}, codes=("200", "250"))
        return {"id": identifier(result["order_id"])}
