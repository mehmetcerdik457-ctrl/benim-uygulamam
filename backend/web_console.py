"""Local read-only acceptance view; execution remains in the existing signed handler."""
from pathlib import Path
import base64
import hashlib
import json
import os
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.omega_acceptance_gate import evaluate, _bounded_json_file

def render(port, handler):
    # Use the already-running backend's config functions (also correct when __main__).
    backend = sys.modules[handler.__class__.__module__]
    result = evaluate(_bounded_json_file(ROOT / "evidence/omega-100-acceptance.json"), ROOT)
    providers = [
        ("OpenAI", backend.configured()),
        ("Gemini", backend._external_config("gemini") is not None),
        ("Claude", backend._external_config("anthropic") is not None),
        ("DeepSeek", backend._external_config("deepseek") is not None),
        ("Yerel LLM (Ollama)", backend._local_config() is not None),
        ("Açık kaynak araması", os.getenv("OMEGA_PUBLIC_RESEARCH_ENABLED") == "true"),
    ]
    payload = {"verified": result["verified"], "production_accepted": result["production_accepted"],
               "findings": [{"id": x["id"], "verdict": x["verdict"]} for x in result["findings"]],
               "providers": [{"name": n, "configured": v} for n, v in providers]}
    data = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    template = (ROOT / "web/omega-console.html").read_text(encoding="utf-8")
    if template.count("__OMEGA_STATUS_JSON__") != 1:
        raise ValueError("invalid console template")
    return template.replace("__OMEGA_STATUS_JSON__", data).encode("utf-8")

def content_policy(page):
    # Hash the exact static JavaScript; no arbitrary inline script is permitted on HTTP.
    text = page.decode("utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", text, re.S)
    if len(scripts) != 1:
        raise ValueError("invalid script template")
    digest = base64.b64encode(hashlib.sha256(scripts[0].encode("utf-8")).digest()).decode("ascii")
    return ("default-src 'none'; script-src 'sha256-" + digest +
            "'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; "
            "form-action 'none'; object-src 'none'; frame-ancestors 'none'")
