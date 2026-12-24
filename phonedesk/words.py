"""How days are written."""
from datetime import timedelta


def day_text(when, today):
    if when == today:
        return "Today"
    if when == today - timedelta(days=1):
        return "Yesterday"
    if today - timedelta(days=7) < when < today:
        return f"{when:%A}"
    return f"{when.day} {when:%B}" + (f" {when.year}" if when.year != today.year else "")
