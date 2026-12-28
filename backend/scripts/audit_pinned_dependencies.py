"""Full audit; accept only the documented, tested, temporary runtime mitigation."""
import datetime
import importlib
import io
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from octalve_backend.pillow_guard import BLOCKED, install

install()
from PIL import Image, __version__
from reportlab.pdfgen import canvas

for module in BLOCKED:
    try:
        importlib.import_module(module)
    except ModuleNotFoundError:
        pass
    else:
        raise SystemExit("Pillow vulnerable module is importable")
buf = io.BytesIO()
Image.new("RGB", (2, 2)).save(buf, format="PNG")
buf.seek(0)
with Image.open(buf) as image:
    image.load()
pdf = io.BytesIO()
document = canvas.Canvas(pdf)
document.drawString(10, 10, "Receipt")
document.save()
assert pdf.getvalue().startswith(b"%PDF-")

audit = subprocess.run([sys.executable, "-m", "pip_audit", "--disable-pip",
                        "--no-deps", "--progress-spinner", "off", "-f", "json",
                        "-r", str(ROOT / "requirements.txt")], capture_output=True, text=True)
print(audit.stdout)
print(audit.stderr, file=sys.stderr)
if audit.returncode not in (0, 1):
    raise SystemExit("Dependency scanner failed")
report = json.loads(audit.stdout)
if not isinstance(report.get("dependencies"), list) or not report["dependencies"]:
    raise SystemExit("Incomplete dependency report")
accepted = 0
for dependency in report["dependencies"]:
    if dependency.get("skip_reason") or "vulns" not in dependency:
        raise SystemExit(f"Unscanned package: {dependency['name']}")
    for issue in dependency["vulns"]:
        identifiers = {issue["id"], *issue.get("aliases", [])}
        if (dependency["name"].lower() == "pillow"
            and dependency["version"] == __version__ == "13.0.0"
            and "CVE-2026-137940" in identifiers
            and not issue.get("fix_versions")
            and datetime.date.today() <= datetime.date(2027, 1, 31)):
            accepted += 1
            print("Temporary runtime mitigation verified: CVE-2026-137940; expires 2027-01-31")
        else:
            raise SystemExit(f"Unmitigated dependency advisory: {dependency['name']} {issue['id']}")
if audit.returncode == 1 and not accepted:
    raise SystemExit("Dependency audit failed without a mitigated advisory")
