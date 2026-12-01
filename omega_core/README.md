# Local candidate (not production)
This isolated Compose profile uses an unpublished PostgreSQL port and a host-local Unix socket API (no published TCP port).
Supply distinct DB/admin and API password files and a previously enrolled P-256 public PEM;
set OMEGA_DB_PASSWORD_FILE, OMEGA_API_PASSWORD_FILE, OMEGA_DEVICE_PUBLIC_FILE, OMEGA_DEVICE_ID,
and OMEGA_API_SOCKET_DIR to a dedicated directory under a private host parent.
Allow container UID 10001 to write the socket directory (host ACL or ownership); never use a shared public parent.
Ensure only the intended container UID can read the mounted API password file (Compose file-secret
permissions depend on the host; use a private directory). No private key is mounted.
Run docker compose -f omega_core/compose.yml up --build --wait.
Check health with curl --unix-socket "$OMEGA_API_SOCKET_DIR/omega.sock" http://localhost/api/health.
Do not run against an existing production DB or remove the persistent volume to upgrade.
Initialization runs on a fresh volume only; migration and key rotation need reviewed procedures.
This remains the single-device fixture protocol, NOT the Android dual-owner/device protocol.
Image tags and bounded dependency ranges require immutable locks and vulnerability review.
