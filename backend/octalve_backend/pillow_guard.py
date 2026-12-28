"""Disable unused Pillow image-expression evaluation (CVE-2026-137940).

Receipts, thumbnails and PDF rendering use image codecs, not ImageMath.
Install before Django initializes applications. Fail closed if a vulnerable
module was already loaded. Remove only after a patched dependency is pinned.
"""
import sys

BLOCKED = ("PIL.ImageMath", "PIL._imagingmath")


def install():
    pil = sys.modules.get("PIL")
    for name in BLOCKED:
        if sys.modules.get(name) is not None or (pil is not None and hasattr(pil, name.split(".")[1])):
            raise RuntimeError("Unsupported Pillow image math module was loaded before startup")
    for name in BLOCKED:
        sys.modules[name] = None
