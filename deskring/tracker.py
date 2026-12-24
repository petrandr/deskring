"""Turns successive snapshots of the phone's calls into events. No D-Bus, no UI."""
from dataclasses import dataclass
import time

RINGING = ("incoming", "waiting")
OUTGOING = ("dialing", "alerting")


@dataclass(frozen=True)
class Call:
    path: str
    gateway: str
    number: str = ""
    name: str = ""
    state: str = ""

    @property
    def ringing(self):
        return self.state in RINGING


class CallTracker:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._seen = {}      # path -> last Call
        self._answered = {}  # path -> time the call was picked up
        self._declined = set()

    def decline(self, path):
        """The user rejected this call here, so it must not count as missed."""
        self._declined.add(path)

    def undo_decline(self, path):
        self._declined.discard(path)

    def duration(self, path):
        start = self._answered.get(path)
        return None if start is None else int(self._clock() - start)

    def update(self, calls):
        """Returns [(event, call)], event being 'incoming', 'missed' or 'ended'."""
        events = []
        now = {c.path: c for c in calls if c.state != "disconnected"}
        for path, old in list(self._seen.items()):
            new = now.get(path)
            # A call never goes back to ringing: it is a new call on a reused path.
            reused = new and new.ringing and (path in self._answered or not old.ringing)
            if new is None or reused:
                missed = (old.ringing and path not in self._answered
                          and path not in self._declined)
                events.append(("missed" if missed else "ended", old))
                del self._seen[path]
                self._answered.pop(path, None)
                self._declined.discard(path)
        for path, call in now.items():
            if path not in self._seen and call.ringing:
                events.append(("incoming", call))
            if call.state in ("active", "held"):
                self._answered.setdefault(path, self._clock())
            self._seen[path] = call
        return events
