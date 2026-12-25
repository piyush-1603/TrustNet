"""Build the demo page: one HTML file that holds the page, the ready-made results and the TrustNet code itself.

    python demo/build.py [output folder]      (default: out/demo)
"""

import base64
import io
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT), str(HERE)]

import engine  # noqa: E402  (needs the two paths above)


def packed_code():
    """The unchanged `trustnet` package, policy.json and the two demo files, as a zip in base64."""
    files = [*sorted((ROOT / "trustnet").glob("*.py")), ROOT / "policy.json", HERE / "engine.py", HERE / "standins.py"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            name = f"trustnet/{path.name}" if path.parent.name == "trustnet" else path.name
            archive.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), path.read_bytes(), zipfile.ZIP_DEFLATED)
    return base64.b64encode(buffer.getvalue()).decode()


def build(folder):
    page = (HERE / "page.html").read_text(encoding="utf-8")
    data = json.dumps(engine.everything()).replace("<", "\\u003c")  # so that no text can close the script tag
    page = page.replace("__DATA__", data).replace("__CODE__", packed_code())
    target = Path(folder) / "index.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page, encoding="utf-8")
    return target


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else ROOT / "out" / "demo"))
