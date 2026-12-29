"""CLOUD-COMMS-01: brand revision only; existing financial layout and facts."""
from importlib import import_module

def render(document):
    return import_module("billing.invoice-template.template_01").render(document,branded=True)
