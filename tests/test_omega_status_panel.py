import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def test_panel_uses_actual_acceptance_and_does_not_echo_secrets(tmp_path,monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY","TEST_PRIVATE_SENTINEL")
    monkeypatch.setenv("GEMINI_MODEL","fixture-model")
    monkeypatch.setenv("OMEGA_EXTERNAL_PROVIDERS","gemini")
    path=tmp_path/"panel.html"
    cmd=[sys.executable,str(ROOT/"scripts/omega_status_panel.py"),"--out",str(path)]
    result=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    page=path.read_text(encoding="utf-8")
    assert "Bağımsız kabul: 0/100" in page
    assert "Üretim kabulü: KAPALI" in page
    assert page.count("Kabul bekliyor")==100
    assert "Canlı doğrulama yapılmadı" in page
    assert "TEST_PRIVATE_SENTINEL" not in page
    assert "fixture-model" not in page
    again=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
    assert again.returncode!=0
    assert path.read_text(encoding="utf-8")==page
