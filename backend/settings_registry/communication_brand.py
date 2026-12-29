"""The shared, fixed Octalve document/email brand. No operator HTML or remote URLs."""
from html import escape
from urllib.parse import urlsplit

COLOURS = ("#E31625", "#0066E0", "#29BE3C", "#FE8022")
TAGLINE = "Advancing businesses for greater growth."
CONSOLE = "https://console.cloud.octalve.com"
LOGO = CONSOLE + "/branding/octalve-cloud-logo.png"

def email_layout(*, heading, text, preheader="", cta_label="", cta_url="", preview=False, details=(), tone="blue"):
    # Only the server-supplied Octalve URL is eligible for a CTA. No arbitrary
    # URLs, markup, tracking pixel or template evaluation are accepted.
    if cta_url:
        parsed = urlsplit(cta_url)
        if parsed.scheme != "https" or parsed.netloc != urlsplit(CONSOLE).netloc:
            raise ValueError("Invalid email action URL.")
    e = lambda value: escape(str(value), quote=True)
    stripe = "".join(f'<td width="25%" bgcolor="{colour}" height="5" style="height:5px;font-size:0">&nbsp;</td>' for colour in COLOURS)
    body = "".join('<p style="font-size:14px;line-height:1.65;color:#435368;margin:0 0 14px;overflow-wrap:anywhere">' +
                   e(part).replace("\n","<br>")+"</p>" for part in text.split("\n\n"))
    bg,fg,symbol={"green":("#e9f7f0","#128253","✓"),"orange":("#fff2e7","#aa5410","!"),"blue":("#eaf3ff","#0064d5","✦")}.get(tone,("#eaf3ff","#0064d5","✦"))
    icon=f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:0 0 16px"><tr><td width="44" height="44" align="center" bgcolor="{bg}" style="border-radius:10px;font-size:24px;font-weight:bold;color:{fg}">{symbol}</td></tr></table>'
    detail_html=""
    if details:
        detail_html='<table width="100%" cellspacing="0" cellpadding="0" bgcolor="#f5f8fb" style="margin:18px 0;border:1px solid #e2e8ef;border-radius:9px">'
        for i,(label,value) in enumerate(details):
            border="border-top:1px solid #e2e8ef;" if i else ""
            detail_html+=f'<tr><td width="43%" style="padding:9px 13px;{border}font-size:12px;color:#657589;vertical-align:top">{e(label)}</td><td align="right" style="padding:9px 13px;{border}font-size:12px;font-weight:600;color:#132337;overflow-wrap:anywhere">{e(value)}</td></tr>'
        detail_html+='</table>'
    logo = LOGO
    if preview:
        # Same bundled logo bytes as PDF, with no network needed in the sandbox.
        from billing.invoice_pdf import _logo
        from base64 import b64encode
        logo = "data:image/png;base64," + b64encode(_logo()).decode("ascii")
    if preview and cta_url:
        cta_url = "#"
    console_link="#" if preview else CONSOLE+"/client"
    action = ""
    if cta_label and cta_url:
        action = (f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:20px 0"><tr>'
                  f'<td bgcolor="#0066DF" style="border-radius:7px"><a href="{e(cta_url)}" '
                  f'style="display:inline-block;padding:12px 18px;font:600 14px Arial,sans-serif;color:#FFFFFF;text-decoration:none">{e(cta_label)}</a></td></tr></table>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(heading)}</title></head><body style="margin:0;padding:0;background:#F3F6FA;color:#122030;font-family:Arial,sans-serif">'
            f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;mso-hide:all">{e(preheader)}</div>'
            '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#F3F6FA"><tr><td align="center" style="padding:16px 8px">'
            '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#FFFFFF" style="max-width:620px;border:1px solid #E1E7EE;border-radius:8px">'
            f'<tr><td><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr>{stripe}</tr></table></td></tr>'
            f'<tr><td style="padding:22px 24px;border-bottom:1px solid #E1E7EE"><img src="{e(logo)}" width="164" alt="Octalve Cloud" style="display:block;width:164px;max-width:100%;height:auto;border:0"></td></tr>'
            f'<tr><td style="padding:24px">{icon}<h1 style="font-size:24px;line-height:1.3;letter-spacing:-.4px;color:#122030;margin:0 0 18px">{e(heading)}</h1>{body}{detail_html}{action}'
            '<p style="font-size:13px;line-height:1.6;color:#435368;margin:18px 0 0">Need assistance? Our support team is available through your Client Console.</p>'
            '<p style="font-size:13px;line-height:1.6;color:#435368;margin:16px 0 0">Kind regards,<br><strong>The Octalve Cloud Team</strong></p></td></tr>'
            f'<tr><td bgcolor="#F2F6FA" style="padding:20px 24px;border-top:1px solid #E1E7EE"><strong style="font-size:12px;color:#122030">{TAGLINE}</strong>'
            f'<p style="font-size:11px;color:#657589;line-height:1.6;margin:8px 0 0">Octalve Cloud &nbsp;·&nbsp; <a style="color:#0066DF" href="{console_link}">Client Console</a></p></td></tr>'
            '</table></td></tr></table></body></html>')
