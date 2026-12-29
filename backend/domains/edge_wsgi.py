"""Dedicated loopback-only WSGI origin for Caddy, never mounted on Cloud API."""
import html
import os
from urllib.parse import parse_qs

os.environ.setdefault("DJANGO_SETTINGS_MODULE","octalve_backend.settings")
import django
django.setup()

from django.db import DatabaseError, close_old_connections
from .domain_edge import active, load
from .dns_authority import hostname
from .models import Domain

HEADERS = [("Cache-Control","no-store"),("Content-Security-Policy","default-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
           ("X-Content-Type-Options","nosniff"),("X-Frame-Options","DENY"),("Referrer-Policy","no-referrer")]


def response(start,status,body=b"",headers=()):
    start(status,HEADERS+list(headers)+[("Content-Length",str(len(body)))])
    return [body]


def application(environ,start):
    close_old_connections()
    try:
        path=environ.get("PATH_INFO")
        if environ.get("REQUEST_METHOD") not in ("GET","HEAD") or path not in ("/allow","/serve","/http"):
            return response(start,"404 Not Found")
        if path=="/allow":
            query=parse_qs(environ.get("QUERY_STRING",""),max_num_fields=1)
            if set(query)!={"domain"} or len(query["domain"])!=1:
                return response(start,"403 Forbidden")
            host=hostname(query["domain"][0])
        else:
            host=hostname(environ.get("HTTP_HOST"))
        domain=Domain.objects.select_related("client").filter(domain_name=host).first()
        if not domain:
            return response(start,"403 Forbidden")
        record=load(domain)
        if not active(domain,record):
            return response(start,"403 Forbidden")
        if path=="/allow":
            return response(start,"200 OK")
        if path=="/http":
            return response(start,"302 Found",headers=[("Location","https://"+host+"/")])
        if record["mode"]=="forwarding":
            # Fixed, owner-verified destination. Never append user path/query.
            return response(start,"302 Found",headers=[("Location",record["destination"])])
        content=("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                 "<title>"+html.escape(host)+"</title><main><h1>"+html.escape(host)+"</h1>"
                 "<p>This domain is parked with Octalve Cloud.</p></main></html>").encode()
        return response(start,"200 OK",content if environ.get("REQUEST_METHOD")=="GET" else b"",
                        [("Content-Type","text/html; charset=utf-8")])
    except (ValueError,TypeError,DatabaseError):
        return response(start,"403 Forbidden")
    finally:
        close_old_connections()
