"""Fixed-origin Linux instance contracts. Never return a vendor password or raw response."""
import ipaddress
import json
import re
from decimal import Decimal
import requests
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization as ssh
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
from django.views.decorators.debug import sensitive_variables

ROOT = {"digitalocean": "https://api.digitalocean.com/v2",
        "hetzner": "https://api.hetzner.cloud/v1", "vultr": "https://api.vultr.com/v2"}
KINDS = {"digitalocean": "droplet", "hetzner": "server", "vultr": "instance"}


class Unavailable(ValueError):
    pass


def require(value):
    if not value:
        raise Unavailable("Compute evidence missing or inconsistent.")


def public_key(value):
    require(isinstance(value, str) and len(value) <= 2048 and "\n" not in value.strip())
    try:
        key = ssh.load_ssh_public_key(value.strip().encode("ascii"))
    except (UnsupportedAlgorithm, UnicodeError, TypeError, ValueError):
        raise Unavailable() from None
    require(isinstance(key, ed25519.Ed25519PublicKey) or
            isinstance(key, rsa.RSAPublicKey) and key.key_size >= 3072)
    return key.public_bytes(ssh.Encoding.OpenSSH, ssh.PublicFormat.OpenSSH).decode("ascii")


def one(rows, **match):
    require(isinstance(rows, list))
    items = [r for r in rows if isinstance(r, dict) and all(r.get(k) == v for k, v in match.items())]
    require(len(items) == 1)
    return items[0]


def resource_id(value):
    value = str(value)
    require(re.fullmatch(r"[1-9][0-9]{0,19}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value))
    return value


def money(value):
    amount = Decimal(str(value))
    require(amount.is_finite() and 0 < amount <= 100000)
    return amount


class Compute:
    def __init__(self, adapter, token):
        require(adapter in ROOT and isinstance(token, str) and re.fullmatch(r"[!-~]{12,4096}", token))
        self.vendor, self._token = adapter, token
        self.kind = KINDS[adapter]
        self.path = "/" + self.kind + "s"

    @sensitive_variables()
    def call(self, path, payload=None, *, params=None):
        try:
            with requests.Session() as session:
                session.trust_env = False
                with session.request("GET" if payload is None else "POST", ROOT[self.vendor] + path,
                        headers={"Authorization": "Bearer " + self._token, "Accept": "application/json"},
                        params=params, json=payload, timeout=(4, 15), allow_redirects=False,
                        stream=True, verify=True) as response:
                    require(response.status_code in ((200,) if payload is None else (200, 201, 202, 204)))
                    data = bytearray()
                    for chunk in response.iter_content(16384):
                        require(len(data) + len(chunk) <= 2_000_000)
                        data.extend(chunk)
                    body = json.loads(data, parse_float=Decimal) if data else {}
                    require(isinstance(body, dict))
                    return body
        except (requests.RequestException, TypeError, ValueError, UnicodeError):
            raise Unavailable("Compute request could not be confirmed.") from None

    def quote(self, sku, region):
        for value in (sku, region):
            require(isinstance(value, str) and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", value))
        currency = "USD"
        if self.vendor == "digitalocean":
            row = one(self.call("/sizes", params={"per_page": 200})["sizes"], slug=sku)
            require(row["available"] is True and region in row["regions"])
            amount = money(row["price_monthly"])
            cpu, ram, image = row["vcpus"], row["memory"], "ubuntu-24-04-x64"
        elif self.vendor == "hetzner":
            row = one(self.call("/server_types", params={"name": sku})["server_types"], name=sku)
            site = one(row["locations"], name=region)
            require(row["architecture"] == "x86" and site["available"] is True and not site.get("deprecation"))
            rates = self.call("/pricing")["pricing"]
            currency = rates["currency"]
            ipv4 = one(rates["primary_ips"], type="ipv4")
            amount = sum(money(one(source["prices"], location=region)["price_monthly"]["gross"])
                         for source in (row, ipv4))
            cpu, ram, image = row["cores"], int(Decimal(str(row["memory"])) * 1024), "ubuntu-24.04"
        else:
            row = one(self.call("/plans", params={"per_page": 500})["plans"], id=sku)
            require(region in row["locations"] and sku in self.call("/regions/" + region + "/availability")["available_plans"])
            amount = money(row["monthly_cost"])
            cpu, ram, image = row["vcpu_count"], row["ram"], 2284
        specs = {"vcpu": cpu, "ram_mb": ram, "disk_gb": row["disk"]}
        require(all(type(n) is int and n > 0 for n in specs.values()) and currency in ("USD", "EUR", "GBP", "NGN"))
        return {"sku": sku, "region": region, "image": image, "specs": specs,
                "monthly": format(amount.normalize(), "f"), "currency": currency}

    def _key(self, name, value):
        key = public_key(value)
        path, singular, field = {
            "digitalocean": ("/account/keys", "ssh_key", "public_key"),
            "hetzner": ("/ssh_keys", "ssh_key", "public_key"),
            "vultr": ("/ssh-keys", "ssh_key", "ssh_key")
        }[self.vendor]
        rows = self.call(path, params={"per_page": 50 if self.vendor == "hetzner" else 200})["ssh_keys"]
        require(isinstance(rows, list))
        matches = [x for x in rows if str(x.get(field, "")).split()[:2] == key.split()]
        require(len(matches) <= 1)
        if matches:
            row = matches[0]
        else:
            row = self.call(path, {"name": name, field: key})[singular]
            require(row.get("name") == name)
            # Some create responses only include the key ID. Read it independently.
            row = self.call(path + "/" + resource_id(row["id"]))[singular]
        require(public_key(row[field]) == key)
        resource_id(row["id"])
        return row["id"]

    def create(self, spec, marker, key_id):
        require(re.fullmatch(r"oc-[a-f0-9]{32}", marker))
        sku, region, image = spec["sku"], spec["region"], spec["image"]
        if self.vendor == "digitalocean":
            data = dict(name=marker, region=region, size=sku, image=image, ssh_keys=[key_id], tags=[marker])
        elif self.vendor == "hetzner":
            data = dict(name=marker, server_type=sku, location=region, image=image,
                        ssh_keys=[key_id], labels={"octalve": marker}, start_after_create=True)
        else:
            data = dict(label=marker, hostname=marker, region=region, plan=sku,
                        os_id=image, sshkey_id=[key_id], tags=[marker])
        return resource_id(self.call(self.path, data)[self.kind]["id"])

    def lookup(self, marker):
        params = ({"tag_name": marker} if self.vendor == "digitalocean" else
                  {"label_selector": "octalve=" + marker} if self.vendor == "hetzner" else {"label": marker})
        rows = self.call(self.path, params=params)[self.kind + "s"]
        key = "label" if self.vendor == "vultr" else "name"
        return resource_id(one(rows, **{key: marker})["id"])

    def inspect(self, spec, marker, instance):
        instance = resource_id(instance)
        row = self.call(self.path + "/" + instance)[self.kind]
        require(resource_id(row["id"]) == instance)
        if self.vendor == "digitalocean":
            require(row["name"] == marker and marker in row["tags"] and row["image"]["slug"] == spec["image"]
                    and row["region"]["slug"] == spec["region"] and row["size_slug"] == spec["sku"])
            ip = one(row["networks"]["v4"], type="public")["ip_address"]
            state = {"active": "active", "off": "suspended"}.get(row["status"])
        elif self.vendor == "hetzner":
            require(row["name"] == marker and row["labels"]["octalve"] == marker and row["image"]["name"] == spec["image"]
                    and row["location"]["name"] == spec["region"] and row["server_type"]["name"] == spec["sku"])
            ip = row["public_net"]["ipv4"]["ip"]
            state = {"running": "active", "off": "suspended"}.get(row["status"])
        else:
            require(row["label"] == marker and marker in row["tags"] and row["os_id"] == spec["image"]
                    and row["plan"] == spec["sku"] and row["region"] == spec["region"] and row["status"] == "active")
            ip = row["main_ip"]
            state = {"running": "active", "stopped": "suspended"}.get(row["power_status"])
        address = ipaddress.IPv4Address(ip)
        require(state and address.is_global and not address.is_multicast)
        return state, str(address)

    def power(self, instance, operation):
        require(operation in ("suspend", "restore"))
        path = self.path + "/" + resource_id(instance)
        stop = operation == "suspend"
        if self.vendor == "digitalocean":
            self.call(path + "/actions", {"type": "power_off" if stop else "power_on"})
        elif self.vendor == "hetzner":
            self.call(path + ("/actions/poweroff" if stop else "/actions/poweron"), {})
        else:
            self.call(path + ("/halt" if stop else "/start"), {})
