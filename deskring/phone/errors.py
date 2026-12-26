import re


def error_text(error):
    """An exception's message without D-Bus's "GDBus.Error:some.name: " prefix."""
    text = getattr(error, "message", "") or str(error)
    return re.sub(r"^GDBus\.Error:[^:]+: ", "", text)
