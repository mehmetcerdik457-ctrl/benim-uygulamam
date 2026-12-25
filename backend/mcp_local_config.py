"""Local process boundary; never populate configuration from HTTP input."""
import os
from backend.mcp_gate import authorize


def authorize_local(token, tool):
    return authorize(os.environ.get('OMEGA_MCP_ENABLED') == '1', token,
                     os.environ.get('OMEGA_MCP_OWNER_DIGEST'), tool)
