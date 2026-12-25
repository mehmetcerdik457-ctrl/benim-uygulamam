"""Local MCP policy; caller must supply independently authenticated identity."""
ALLOWED_TOOLS = frozenset({'list_pages', 'take_snapshot'})
def allowed(enabled, verified_owner, tool):
    return (enabled is True and verified_owner is True
            and type(tool) is str and tool in ALLOWED_TOOLS)
