"""When to ask, once, for a donation: after enough real calls and some time. What is kept
for it, {"calls", "since", "done"}, stays on this computer."""
from datetime import datetime, timedelta

CALLS, DAYS = 10, 7
SECONDS = 30  # a shorter call may not have gone well


class Talks:
    """Tells which calls have ended after a real conversation."""
    def __init__(self):
        self.began = {}  # call path: when it was answered

    def ended(self, calls, now):
        """How many just did. now is in seconds."""
        paths = {c.path for c in calls}
        over = [path for path in self.began if path not in paths]
        count = sum(now - self.began.pop(path) >= SECONDS for path in over)
        for call in calls:
            if call.state == "active":
                self.began.setdefault(call.path, now)
        return count


def counted(kept, more, now):
    """What to keep after more calls."""
    return {"since": now.isoformat(), **kept, "calls": kept.get("calls", 0) + more}


def is_time(kept, now):
    return (not kept.get("done") and kept.get("calls", 0) >= CALLS
            and datetime.fromisoformat(kept["since"]) <= now - timedelta(days=DAYS))
