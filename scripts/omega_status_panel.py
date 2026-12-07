#!/usr/bin/env python3
"""Offline, read-only status report. Configuration is not connectivity evidence."""
import argparse
import html
import json
import os
import sys
from pathlib import Path
from omega_acceptance_gate import evaluate, _bounded_json_file

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import server

def render():
    result = evaluate(_bounded_json_file(ROOT / "evidence/omega-100-acceptance.json"), ROOT)
    states = [
        ("OpenAI", server.configured()),
        ("Gemini", server._external_config("gemini") is not None),
        ("Claude", server._external_config("anthropic") is not None),
        ("DeepSeek", server._external_config("deepseek") is not None),
        ("Yerel LLM (Ollama)", server._local_config() is not None),
        ("Açık kaynak araması", os.getenv("OMEGA_PUBLIC_RESEARCH_ENABLED") == "true"),
    ]
    rows = "".join("<tr><td>"+html.escape(name)+"</td><td>"+("Yapılandırılmış" if enabled else "Kapalı veya eksik")+"</td><td>Canlı doğrulama yapılmadı</td></tr>" for name,enabled in states)
    findings = "".join("<tr><td>"+html.escape(row["id"])+"</td><td>"+("Doğrulandı" if row["verdict"]=="VERIFIED" else "Kabul bekliyor")+"</td></tr>" for row in result["findings"])
    return """<!doctype html><html lang="tr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>OMEGA · Denetim Paneli</title>
<style>body{font:16px system-ui,sans-serif;background:#111827;color:#e5e7eb;margin:0}main{max-width:880px;margin:auto;padding:24px}h1,h2{color:#f8fafc}table{width:100%;border-collapse:collapse;background:#1f2937}td,th{text-align:left;padding:10px;border-bottom:1px solid #374151}strong{color:#fbbf24}small{color:#cbd5e1}.summary{padding:16px;background:#1f2937;border-left:4px solid #fbbf24}</style><main><h1>OMEGA · Denetim Paneli</h1><p>Salt okunur, çevrimdışı rapor. Üretim veya canlı model bağlantısı kanıtı değildir.</p>"""+f'<div class="summary"><strong>Bağımsız kabul: {result["verified"]}/{result["evaluated"]}</strong><p>Üretim kabulü: {"ONAYLI" if result["production_accepted"] else "KAPALI"}</p></div>'+"""<h2>Model ve araştırma yapılandırması</h2><table><thead><tr><th>Sağlayıcı</th><th>Ayar</th><th>Bağlantı kanıtı</th></tr></thead><tbody>"""+rows+"""</tbody></table><h2>100 madde kabul durumu</h2><table><thead><tr><th>Madde</th><th>Sonuç</th></tr></thead><tbody>"""+findings+"</tbody></table><p><small>Gizli anahtar, ham kaynak metni, kimlik veya kullanıcı verisi gösterilmez. Bu rapor dağıtım yetkisi vermez.</small></p></main></html>"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    # Exclusive create; never replace an existing file.
    with args.out.open("x", encoding="utf-8") as fh:
        fh.write(render())

if __name__ == "__main__":
    main()
