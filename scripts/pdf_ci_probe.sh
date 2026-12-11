set -eu
mkdir -p metadata_evidence
probe() {
  python - <<'PY'
import os, subprocess
from backend.pdf_text import SANDBOX
assert os.geteuid() != 0, 'PDF probe must run unprivileged'
p = subprocess.run([*SANDBOX, '/usr/bin/true'], capture_output=True, timeout=8)
print('sandbox_exit=', p.returncode)
print(p.stderr[:500].decode('utf-8', 'replace'))
raise SystemExit(0 if p.returncode == 0 and not p.stderr else 1)
PY
}
if probe > metadata_evidence/pdf-isolation-probe.log 2>&1; then
  cat metadata_evidence/pdf-isolation-probe.log
else
  cat metadata_evidence/pdf-isolation-probe.log
  profile=/usr/share/apparmor/extra-profiles/bwrap-userns-restrict
  if grep -Eiq 'namespace|uid_map|operation not permitted|permission denied|RTM_NEWADDR' metadata_evidence/pdf-isolation-probe.log \
    && sudo aa-enabled --quiet && test -f "$profile" \
    && dpkg-query -S "$profile" | grep -q '^apparmor-profiles:'; then
    before=$(sysctl -n kernel.apparmor_restrict_unprivileged_userns)
    sudo apparmor_parser -r "$profile"
    test "$before" = "$(sysctl -n kernel.apparmor_restrict_unprivileged_userns)"
    echo 'Loaded distribution-provided bwrap profile; global restriction unchanged.' >> metadata_evidence/pdf-isolation-probe.log
    probe > metadata_evidence/pdf-isolation-retry.log 2>&1 || true
    cat metadata_evidence/pdf-isolation-retry.log
  fi
fi
