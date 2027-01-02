"""Actual Chromium + production Next build + local Django. No production credentials."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

assert os.environ.get("CI")=="true" and not os.environ.get("VERCEL_ENV")
BASE="http://localhost:3000"
ARTIFACT=Path(__file__).resolve().parent.parent/"browser-fixture-evidence"
ARTIFACT.mkdir(exist_ok=True)
PASSWORD="Synthetic-only-Browser-2026!"

def capture(page,name,width):
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 3"), "Horizontal document overflow: "+name
    page.screenshot(path=str(ARTIFACT/f"{name}-{width}.png"),full_page=True,animations="disabled")

def browser_get(page,path):
    # Use Chromium cookie semantics (including localhost Secure cookies), not
    # Playwright\'s separate HTTP client cookie implementation.
    return page.evaluate("""async path => {
        const response = await fetch(path, {credentials: "same-origin", cache: "no-store"});
        return {status: response.status, ok: response.ok, body: await response.json()};
    }""",path)

def login(page,role,target):
    page.goto(BASE+"/login?next="+target,wait_until="domcontentloaded")
    page.locator('input[name="email"]').fill(({"admin":"admin","staff":"staff","client":"owner"}[role])+"@fixture.example.test")
    page.locator('input[name="password"]').fill(PASSWORD)
    with page.expect_response(lambda r: r.request.method=="POST" and r.url.rstrip("/")==BASE+"/api/cloud/auth/jwt/create" and not 300<=r.status<400,timeout=45000) as login_response:
        page.get_by_role("button",name="Sign in",exact=True).click()
    assert login_response.value.ok, f"Sign-in HTTP {login_response.value.status}"
    # Exact URL: the previous glob also matched /login?next=/admin/...
    page.wait_for_url(BASE+target,timeout=45000)
    assert page.evaluate("location.pathname")==target
    auth=browser_get(page,"/api/auth/session")
    assert auth["ok"] and auth["body"].get("authenticated") is True, f"Browser session unavailable: {auth['status']}"
    cookies=page.context.cookies()
    assert any(c["name"]=="__Host-octalve_console_access" and c["secure"] and c["httpOnly"] for c in cookies), "Expected secure HttpOnly session cookie"
    assert page.evaluate("!localStorage.getItem('octalve_console_access_token') && !sessionStorage.getItem('octalve_console_access_token')")

def qualify_integration_ui(page,width):
    # Explicit synthetic browser contract: no supplier or live credential calls.
    connection_id="11111111-1111-4111-8111-111111111111"
    rows=[]
    schema={"execution_enabled":False,"integrations":[{"key":"resend","name":"Resend","fields":{"sending_domain":"domain"},"secret_fields":["api_key"],"enabled_for_execution":False,"supports_verification":True}]}
    def handle(route):
        path=route.request.url.split("?")[0]
        method=route.request.method
        if path.endswith("/providers/connections/schemas/"):
            route.fulfill(json=schema)
        elif path.endswith("/providers/security/stepup/"):
            route.fulfill(json={"verified":True,"kind":"totp","enrollment_available":False,"credential_submission_available":True,"approved_draft_adapters":["resend"],"provider_execution_enabled":False})
        elif path.endswith("/providers/connections/") and method=="GET":
            route.fulfill(json={"results":rows,"truncated":False,"execution_enabled":False})
        elif path.endswith("/providers/connections/") and method=="POST":
            body=route.request.post_data_json
            assert body["secrets"]=={"api_key":"synthetic-only-key"} and body["totp_code"]=="001234"
            assert body["confirm_password"]==PASSWORD and body["environment"]=="live"
            rows.append({"id":connection_id,"adapter_key":"resend","label":"Synthetic Cloud Sender","environment":"live","state":"draft","credential_version":1,"credential_configured":True,"execution_enabled":False,"verification_status":"awaiting_verification","last_verified_at":None,"supports_verification":True})
            route.fulfill(status=201,json=rows[0])
        elif path.endswith("/"+connection_id+"/verify/") and method=="POST":
            body=route.request.post_data_json
            assert body=={"confirm_password":PASSWORD,"totp_code":"004567"}
            rows[0].update(verification_status="verified",last_verified_at="2026-01-01T00:00:00Z")
            route.fulfill(json={"verified":True,"adapter_key":"resend","credential_version":1,"execution_enabled":False,"checked_at":rows[0]["last_verified_at"],"evidence":{}})
        else:
            route.continue_()
    page.route("**/api/cloud/providers/**",handle)
    page.goto(BASE+"/admin/integrations?provider=resend",wait_until="domcontentloaded")
    sheet=page.get_by_role("dialog")
    key=sheet.get_by_label("API key",exact=True)
    expect(key).to_be_visible(timeout=30000)
    expect(key).to_have_attribute("type","password")
    key.fill("synthetic-only-key")
    sheet.get_by_role("button",name="Show API key",exact=True).click()
    expect(key).to_have_attribute("type","text")
    sheet.get_by_role("button",name="Hide API key",exact=True).click()
    expect(key).to_have_attribute("type","password")
    sheet.get_by_label("Connection name",exact=True).fill("Synthetic Cloud Sender")
    sheet.get_by_label("Account type",exact=True).select_option("live")
    sheet.get_by_label("Sending Domain",exact=True).fill("example.test")
    sheet.get_by_label("Account password",exact=True).fill(PASSWORD)
    sheet.get_by_role("button",name="Show Account password",exact=True).click()
    expect(sheet.get_by_label("Account password",exact=True)).to_have_attribute("type","text")
    sheet.get_by_label("Fresh authenticator code",exact=True).fill("001234")
    sheet.get_by_role("button",name="Hide Account password",exact=True).click()
    capture(page,"integration-connect",width)
    sheet.get_by_role("button",name="Save connection securely",exact=True).click()
    expect(sheet.get_by_role("button",name="Verify access",exact=True)).to_be_visible(timeout=30000)
    expect(key).to_have_count(0)
    expect(sheet.get_by_role("button",name="Add connection",exact=True)).to_be_visible()
    sheet.get_by_label("Current account password",exact=True).fill(PASSWORD)
    sheet.get_by_label("Fresh authenticator code",exact=True).fill("004567")
    capture(page,"integration-verify",width)
    sheet.get_by_role("button",name="Verify access",exact=True).click()
    expect(sheet.get_by_role("heading",name="Authorize transactional sender",exact=True)).to_be_visible(timeout=30000)
    expect(sheet.get_by_role("button",name="Verify access",exact=True)).to_have_count(0)
    expect(sheet.get_by_role("button",name="Recheck provider access",exact=True)).to_be_visible()
    sheet.get_by_role("button",name="Add connection",exact=True).click()
    expect(key).to_have_value("")
    sheet.get_by_role("button",name="Cancel",exact=True).click()
    expect(key).to_have_count(0)
    capture(page,"integration-next-action",width)
    page.unroute("**/api/cloud/providers/**",handle)

def qualify_auth_layout(browser):
    # The form appearance is qualified without submitting credentials.
    for width,height in ((320,667),(390,844),(768,1024),(1024,768),(1440,900)):
        with browser.new_context(viewport={"width":width,"height":height},is_mobile=width<751,has_touch=width<751,device_scale_factor=1) as context:
            page=context.new_page()
            for path in (("/login","/signup","/forgot-password") if width==320 else ("/login",)):
                page.goto(BASE+path,wait_until="domcontentloaded")
                footer=page.locator("footer").last
                holding=footer.get_by_role("link",name="Octalve Holding",exact=True)
                expect(holding).to_have_attribute("href","https://octalve.com")
                expect(holding).to_have_css("color","rgb(0, 100, 224)")
                logo=page.get_by_role("img",name="Octalve Cloud",exact=True)
                expect(logo).to_be_visible()
                assert logo.bounding_box()["width"] <= (113 if width<751 else 146)
                if path=="/login":
                    assert logo.bounding_box()["width"] >= (100 if width<751 else 140)
                    expect(page.get_by_role("button",name="Sign in",exact=True)).to_be_visible()
                if width<751:
                    for label in ("Privacy Policy","Terms of Service"):
                        expect(footer.get_by_role("link",name=label,exact=True)).to_be_visible()
                    left=footer.get_by_role("link",name="Privacy Policy",exact=True).bounding_box()
                    right=footer.get_by_role("link",name="Terms of Service",exact=True).bounding_box()
                    assert abs(left["y"]-right["y"]) <= 2, "Mobile legal links must share a row"
                    assert abs((left["x"]+right["x"]+right["width"])/2-width/2) <= 4, "Mobile legal links must be centered"
                main=page.locator("main[data-auth-theme]")
                artwork=page.locator("[data-auth-artwork] img")
                card=page.get_by_role("region",name="Octalve Cloud account access")
                expect(main).to_have_attribute("data-auth-theme","dark")
                expect(main).to_have_css("background-color","rgb(7, 17, 31)")
                expect(artwork).to_have_attribute("alt","")
                page.wait_for_function("() => { const img=document.querySelector('[data-auth-artwork] img'); return img && img.complete && img.naturalWidth===960; }",timeout=15000)
                art_box=artwork.bounding_box()
                card_box=card.bounding_box()
                assert art_box and card_box
                if width<751:
                    assert art_box["y"]<card_box["y"], "Mobile sculpture must sit above the card"
                    assert art_box["y"]+art_box["height"]<=card_box["y"]+16, "Mobile sculpture must not overlap fields"
                    assert abs(art_box["x"]+art_box["width"]/2-card_box["x"]-card_box["width"]/2)<=3
                else:
                    assert art_box["x"]+art_box["width"]<=card_box["x"]+2, "Desktop artwork must stay left of the form"
                capture(page,"auth-"+path.strip("/"),width)
                if path=="/login":
                    page.get_by_role("button",name="Switch to light background",exact=True).click()
                    expect(main).to_have_attribute("data-auth-theme","light")
                    expect(main).to_have_css("background-color","rgb(255, 255, 255)")
                    expect(page.get_by_role("button",name="Sign in",exact=True)).to_be_enabled()
                    capture(page,"auth-login-light",width)
                    page.reload(wait_until="domcontentloaded")
                    expect(main).to_have_attribute("data-auth-theme","light")
                    page.get_by_role("button",name="Switch to dark background",exact=True).click()
                    expect(main).to_have_attribute("data-auth-theme","dark")

def qualify_branded_loader(browser):
    # A held synthetic sign-in request must show the approved asset without
    # altering the disabled submit state or contacting a real auth provider.
    for motion,extension in (("no-preference","gif"),("reduce","svg")):
        with browser.new_context(reduced_motion=motion) as context:
            page=context.new_page()
            page.goto(BASE+"/login",wait_until="domcontentloaded")
            page.locator('input[name="email"]').fill("loader-fixture@example.test")
            page.locator('input[name="password"]').fill(PASSWORD)
            def hold_request(route):
                loader=page.locator("button [data-cloud-loader]")
                expect(loader).to_be_visible()
                expect(page.locator("button:has([data-cloud-loader])")).to_be_disabled()
                expect(loader).to_have_attribute("aria-hidden","true")
                page.wait_for_function("(ext) => { const img=document.querySelector('button [data-cloud-loader] img'); return img && img.complete && img.naturalWidth>0 && img.currentSrc.endsWith('/branding/octalve-cloud-loader.'+ext); }",arg=extension,timeout=15000)
                route.fulfill(status=401,json={"detail":"Synthetic rejected sign-in"})
            page.route("**/api/cloud/auth/jwt/create*",hold_request)
            with page.expect_response(lambda r: r.request.method=="POST" and "/api/cloud/auth/jwt/create" in r.url,timeout=30000):
                page.get_by_role("button",name="Sign in",exact=True).click()
            expect(page.get_by_role("button",name="Sign in",exact=True)).to_be_enabled()
            expect(page.locator("button [data-cloud-loader]")).to_have_count(0)

def verify_public_typography(page, engine):
    result=page.evaluate("""async () => {
      await document.fonts.ready;
      const style=getComputedStyle(document.body);
      const family=style.fontFamily.split(",")[0].trim();
      const faces=await Promise.all([400,500].map(weight=>document.fonts.load(weight+" 16px "+family,"Welcome Octalve")));
      return {family, weight:style.fontWeight, synthesis:style.fontSynthesisWeight,
              size:style.fontSize, leading:style.lineHeight, tracking:style.letterSpacing,
              loaded:faces.every(group=>group.some(f=>f.status==="loaded"))};
    }""")
    assert "inter" in result["family"].lower() and result["loaded"], f"{engine}: {result}"
    assert result["weight"]=="400" and result["synthesis"]=="none", f"{engine}: {result}"
    assert result["size"]=="16px" and result["leading"]=="24px" and result["tracking"]=="normal", f"{engine}: {result}"
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 3")

def qualify_typography(browser, engine):
    with browser.new_context(viewport={"width":1440,"height":900}) as context:
        page=context.new_page()
        page.goto(BASE+"/login",wait_until="domcontentloaded")
        verify_public_typography(page,engine)
        expect(page.get_by_role("heading",name="Welcome back",exact=True)).to_have_css("font-weight","400")
        expect(page.locator('input[name="email"]')).to_have_css("font-weight","400")
        expect(page.get_by_role("button",name="Sign in",exact=True)).to_have_css("font-weight","500")
        capture(page,"font-"+engine+"-login",1440)
        page.set_viewport_size({"width":390,"height":844})
        verify_public_typography(page,engine)
        capture(page,"font-"+engine+"-login",390)
        page.set_viewport_size({"width":1440,"height":900})
        login(page,"client","/client")
        expect(page.get_by_role("heading",name="Account overview",exact=True)).to_be_visible(timeout=30000)
        expect(page.locator("h1").first).to_have_css("font-weight","400")
        expect(page.locator("#account-overview-heading")).to_have_css("font-weight","400")
        verify_public_typography(page,engine)
        capture(page,"font-"+engine+"-client",1440)
        page.set_viewport_size({"width":390,"height":844})
        verify_public_typography(page,engine)
        capture(page,"font-"+engine+"-client",390)
    for role in ("admin","staff"):
        with browser.new_context(viewport={"width":1440,"height":900}) as context:
            page=context.new_page()
            login(page,role,"/"+role)
            expect(page.locator("#console-main")).to_be_visible(timeout=30000)
            verify_public_typography(page,engine)
            capture(page,"font-"+engine+"-"+role,1440)

with sync_playwright() as pw:
    firefox=pw.firefox.launch()
    try:
        qualify_typography(firefox,"firefox")
    finally:
        firefox.close()
    browser=pw.chromium.launch()
    qualify_typography(browser,"chromium")
    qualify_auth_layout(browser)
    qualify_branded_loader(browser)
    for width,height in ((1440,900),(390,844)):
        with browser.new_context(viewport={"width":width,"height":height}) as admin:
            page=admin.new_page()
            login(page,"admin","/admin/settings/cron-jobs")
            expect(page.get_by_role("heading",name="Hosting renewal policy",exact=True)).to_be_visible(timeout=30000)
            expect(page.get_by_role("heading",name="Nonpayment lifecycle",exact=True)).to_be_visible()
            expect(page.get_by_role("heading",name="Cancellation and retention",exact=True)).to_be_visible()
            expect(page.get_by_text("Renewal authority is not enabled.",exact=True)).to_be_visible(timeout=30000)
            for route in ("renewal-policy","lifecycle-policy","cancellation-policy"):
                response=browser_get(page,"/api/cloud/services/"+route+"/")
                assert response["ok"] and response["body"]["available"] is False, f"{route}: {response['status']}"
            capture(page,"admin-lifecycle",width)
            page.goto(BASE+"/admin/settings/mail",wait_until="domcontentloaded")
            page.get_by_role("link",name="Open Communications Studio",exact=True).click()
            page.wait_for_url(BASE+"/admin/settings/notifications",timeout=30000)
            expect(page.get_by_role("heading",name="Communications Studio",exact=True)).to_be_visible(timeout=30000)
            expect(page.locator("iframe[title='Customer email visual preview']")).to_be_visible(timeout=30000)
            expect(page.frame_locator("iframe[title='Customer email visual preview']").get_by_role("heading",name="Welcome to Octalve Cloud",exact=True)).to_be_visible(timeout=30000)
            templates=browser_get(page,"/api/cloud/settings/console-mail/templates/")
            assert templates["ok"] and templates["body"]["total"]>=34 and templates["body"]["missing_defaults"]==0
            capture(page,"admin-communications",width)
            page.get_by_role("button",name="Delivery history",exact=True).click()
            expect(page.get_by_role("heading",name="Email delivery providers",exact=True)).to_be_visible(timeout=30000)
            expect(page.get_by_role("heading",name="Delivery queue",exact=True)).to_be_visible()
            outbox=browser_get(page,"/api/cloud/settings/console-mail/outbox/")
            assert outbox["ok"] and outbox["body"]["sender_ready"] is False
            capture(page,"admin-mail",width)
            page.get_by_role("link",name="Invoice Studio",exact=True).click()
            page.wait_for_url(BASE+"/admin/invoice-designer",timeout=30000)
            expect(page.get_by_role("heading",name="Invoice Studio",exact=True)).to_be_visible(timeout=30000)
            expect(page.locator("iframe[title='Invoice document preview']")).to_be_visible(timeout=30000)
            assert page.locator("iframe[title='Invoice document preview']").get_attribute("src").startswith("blob:")
            catalogue=browser_get(page,"/api/cloud/billing/invoices/templates/")
            assert catalogue["ok"] and any(t["id"]=="template_02" and t["is_default"] for t in catalogue["body"]["templates"])
            capture(page,"admin-invoice-studio",width)
            page.goto(BASE+"/admin/integrations",wait_until="domcontentloaded")
            expect(page.get_by_role("heading",name="Integration Store",exact=True)).to_be_visible(timeout=30000)
            capture(page,"admin-integrations",width)
            qualify_integration_ui(page,width)
        with browser.new_context(viewport={"width":width,"height":height}) as client:
            page=client.new_page()
            login(page,"client","/client/services")
            expect(page.get_by_role("heading",name="My services",exact=False).first).to_be_visible(timeout=30000)
            expect(page.get_by_text("fixture-own.example.test",exact=False).filter(visible=True).first).to_be_visible(timeout=30000)
            expect(page.get_by_text("fixture-other.example.test",exact=False)).to_have_count(0)
            for route in ("renewal-policy","lifecycle-policy","cancellation-policy"):
                assert browser_get(page,"/api/cloud/services/"+route+"/")["status"]==403
            assert browser_get(page,"/api/cloud/settings/console-mail/templates/")["status"]==403
            assert browser_get(page,"/api/cloud/billing/invoices/templates/")["status"]==403
            capture(page,"client-services",width)
    browser.close()
print("PASS: local authenticated admin and customer routes, desktop/mobile, ownership and denied policy access; no production credentials.")
