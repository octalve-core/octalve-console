"""EPP session authentication (RFC 5730/5734), not registry commercial authority.

NiRA connection details are supplied by accreditation, never guessed. The
operator allowlists an exact host per environment. Only TLS-authenticated EPP
login and logout are sent; registry extensions require an approved profile.
"""
import os
import re
import socket
import ssl
import struct
import time
import uuid
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from django.views.decorators.debug import sensitive_variables
from .pinned_egress import public_ip

EPP = "urn:ietf:params:xml:ns:epp-1.0"
DOMAIN = "urn:ietf:params:xml:ns:domain-1.0"
MAX_FRAME = 65536
HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\Z")


class EPPUnavailable(ValueError):
    """Never include remote XML, credentials or network errors in the message."""
    def __str__(self):
        return "Registry session could not be verified."


def allowed_host(host, environment):
    if environment not in ("live", "test") or not isinstance(host, str):
        raise EPPUnavailable()
    host = host.lower()
    approved = os.getenv("CLOUD_NIRA_EPP_" + environment.upper() + "_HOST", "").lower().strip()
    if len(host) > 253 or not HOST.fullmatch(host) or host != approved:
        raise EPPUnavailable()
    return host


def _tag(name):
    return "{"+EPP+"}"+name


def _child(parent, tag, value=None):
    node = ET.SubElement(parent, _tag(tag))
    node.text = value
    return node


def _receive(sock, n, deadline):
    result = bytearray()
    while len(result) < n:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise EPPUnavailable()
        sock.settimeout(remaining)
        chunk = sock.recv(n - len(result))
        if not chunk:
            raise EPPUnavailable()
        result.extend(chunk)
    return bytes(result)


def _read(sock, deadline):
    length = struct.unpack("!I", _receive(sock, 4, deadline))[0]
    if not 4 < length <= MAX_FRAME:
        raise EPPUnavailable()
    root = fromstring(_receive(sock, length-4, deadline))
    if root.tag != _tag("epp"):
        raise EPPUnavailable()
    return root


def _command(sock, kind, deadline, *, username=None, password=None):
    root = ET.Element(_tag("epp"))
    command = _child(root, "command")
    operation = _child(command, kind)
    if kind == "login":
        _child(operation, "clID", username)
        _child(operation, "pw", password)
        options = _child(operation, "options")
        _child(options, "version", "1.0")
        _child(options, "lang", "en")
        services = _child(operation, "svcs")
        _child(services, "objURI", DOMAIN)
    elif kind != "logout":
        raise EPPUnavailable()
    txid = "octalve-" + uuid.uuid4().hex
    _child(command, "clTRID", txid)
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    remaining = deadline - time.monotonic()
    if remaining <= 0 or len(xml)+4 > MAX_FRAME:
        raise EPPUnavailable()
    sock.settimeout(remaining)
    sock.sendall(struct.pack("!I", len(xml)+4)+xml)
    response = _read(sock, deadline).find(_tag("response"))
    if response is None:
        raise EPPUnavailable()
    results = response.findall(_tag("result"))
    transaction = response.find(_tag("trID"))
    if (len(results) != 1 or results[0].get("code") != ("1000" if kind == "login" else "1500")
            or transaction is None or transaction.findtext(_tag("clTRID")) != txid
            or not transaction.findtext(_tag("svTRID"))):
        raise EPPUnavailable()


def _connect(host, environment, deadline):
    # Resolve only the operator-pinned name; connect to the validated address,
    # then verify the original host's certificate. No HTTP proxies/redirects.
    addresses = socket.getaddrinfo(host, 700, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    if not addresses:
        raise EPPUnavailable()
    for entry in addresses:
        public_ip(entry[4][0])
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    prefix = "CLOUD_NIRA_EPP_" + environment.upper()
    cert, key = os.getenv(prefix+"_CLIENT_CERT", ""), os.getenv(prefix+"_CLIENT_KEY", "")
    if bool(cert) != bool(key):
        raise EPPUnavailable()
    if cert:
        ctx.load_cert_chain(cert, key)
    family, socktype, protocol, _, address = addresses[0]
    raw = socket.socket(family, socktype, protocol)
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise EPPUnavailable()
        raw.settimeout(remaining)
        raw.connect(address)
        return ctx.wrap_socket(raw, server_hostname=host)
    except BaseException:
        raw.close()
        raise


@sensitive_variables("credentials")
def verify_access(public_settings, credentials, environment):
    try:
        host = allowed_host(public_settings["registry_host"], environment)
        deadline = time.monotonic()+12
        with _connect(host, environment, deadline) as sock:
            greeting = _read(sock, deadline).find(_tag("greeting"))
            if greeting is None:
                raise EPPUnavailable()
            menu = greeting.find(_tag("svcMenu"))
            if (menu is None or "1.0" not in [x.text for x in menu.findall(_tag("version"))]
                    or "en" not in [x.text for x in menu.findall(_tag("lang"))]
                    or DOMAIN not in [x.text for x in menu.findall(_tag("objURI"))]):
                raise EPPUnavailable()
            _command(sock, "login", deadline, username=public_settings["registrar_id"],
                     password=credentials["registry_password"])
            # A successful login is evidence of authentication, not registration,
            # balance, accreditation, transfer or fee-extension capability.
            _command(sock, "logout", deadline)
        return {"authenticated": True, "protocol": "EPP 1.0", "read_only": True,
                "execution_enabled": False, "registry_profile_required": True}
    except (OSError, ValueError, TypeError, KeyError, ET.ParseError, DefusedXmlException, struct.error):
        raise EPPUnavailable() from None
