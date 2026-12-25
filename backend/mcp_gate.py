"""Local authorization gate; digest must come from trusted configuration."""
from backend.owner_auth import verify_owner
from backend.chrome_mcp_policy import allowed


def authorize(enabled, token, digest, tool):
    return allowed(enabled, verify_owner(token, digest), tool)
