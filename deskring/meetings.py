"""When the computer's calendars say that the user is in a meeting.

Only times are kept, in memory. The calendars are read by a process of its own, this file run
as a program, so that Deskring works without the calendar library and is not held up by it."""
from datetime import datetime, timezone
import json
import os
import re
import subprocess
import sys
import threading
import time

from gi.repository import GLib, GObject

EVERY = 300  # seconds: how soon a meeting that was just added is known
REFRESH = 15  # for the calendars to fetch what is new, which they do seldom by themselves
LONGEST = 90  # for all of one reading
BEHIND, AHEAD = 12 * 3600, 36 * 3600
MISSING = 3  # exit status without the library


def judge(text, mine=""):
    """(whether the event keeps the user busy, whether others take part), from its iCalendar
    text and the calendar owner's address."""
    text = re.sub(r"\r?\n[ \t]", "", text)  # folded lines
    text = re.sub(r"BEGIN:VALARM.*?END:VALARM", "", text, flags=re.S)
    values, answer, others = {}, "", False
    for line in text.splitlines():
        head, _, value = line.partition(":")
        name, *parameters = head.upper().split(";")
        if name == "ATTENDEE":
            if mine and value.strip().lower().removeprefix("mailto:") == mine.lower():
                answer = next((p.partition("=")[2] for p in parameters
                               if p.startswith("PARTSTAT=")), "")
            elif not {"CUTYPE=ROOM", "CUTYPE=RESOURCE"} & set(parameters):
                others = True
        else:
            values.setdefault(name, (value.strip().upper(), parameters))

    def value(name):
        return values.get(name, ("", []))[0]
    all_day = "VALUE=DATE" in values.get("DTSTART", ("", []))[1] or len(value("DTSTART")) == 8
    free = all_day or value("STATUS") == "CANCELLED" or answer == "DECLINED" or (
        value("TRANSP") == "TRANSPARENT"
        or value("X-MICROSOFT-CDO-BUSYSTATUS") in ("FREE", "WORKINGELSEWHERE"))
    return not free, others


def join(times):
    """Meetings that overlap or follow each other at once are one."""
    out = []
    for start, end in sorted(times):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        elif end > start:
            out.append((start, end))
    return out


class Meetings(GObject.Object):
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, folder):
        """folder: where the deskring package is"""
        super().__init__()
        self.folder = folder
        self.times = []  # (start, end, whether with others), in seconds since 1970
        self.state = ""  # "missing" the library, "none" for no calendars, or "ready"
        self._timer, self._reading = 0, False

    def start(self):
        if not self._timer:
            self._timer = GLib.timeout_add_seconds(EVERY, self._read)
            self._read()

    def stop(self):
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer, self.times, self.state = 0, [], ""

    def _blocks(self, others_only):
        return join((s, e) for s, e, others in self.times if others or not others_only)

    def now(self, now, others_only):
        """The (start, end) of the meeting at this moment, or None."""
        return next(((s, e) for s, e in self._blocks(others_only) if s <= now < e), None)

    def next(self, now, others_only):
        return next((s for s, _e in self._blocks(others_only) if s > now), None)

    def _read(self):
        if not self._reading:
            self._reading = True
            threading.Thread(target=self._run, daemon=True).start()
        return GLib.SOURCE_CONTINUE

    def _run(self):
        status = 1
        try:
            with subprocess.Popen(
                    [sys.executable, "-m", "deskring.meetings"], stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                    env=os.environ | {"PYTHONPATH": self.folder}) as process:
                for line in process.stdout:  # what is known, then what is new
                    GLib.idle_add(self._heard, line)
            status = process.returncode
        except OSError:
            pass
        GLib.idle_add(self._done, status)

    def _heard(self, line):
        try:
            said = json.loads(line)
            times = [(int(s), int(e), bool(o)) for s, e, o in said["times"]]
        except (ValueError, KeyError, TypeError):
            return
        if self._timer:
            self.times, self.state = times, "ready" if said.get("calendars") else "none"
            self.emit("changed")

    def _done(self, status):
        self._reading = False
        if status == MISSING and self._timer:
            self.times, self.state = [], "missing"
            self.emit("changed")


# The program

def _connect(ECal, source):
    """connect_sync() would always wait its full time, as nothing runs its main loop."""
    loop, out = GLib.MainLoop(), []

    def done(_source, result):
        try:
            out.append(ECal.Client.connect_finish(result))
        except GLib.Error:
            pass
        loop.quit()
    ECal.Client.connect(source, ECal.ClientSourceType.EVENTS, 10, None, done)
    loop.run()
    return out[0] if out else None


def _times(ECal, client, since, until):
    mine = client.get_backend_property_sync(
        ECal.BACKEND_PROPERTY_CAL_EMAIL_ADDRESS, None)[1] or ""
    zone, found = client.get_default_timezone(), set()

    def came(event, start, end, *_):
        busy, others = judge(event.as_ical_string(), mine)
        if busy:
            found.add((start.as_timet_with_zone(start.get_timezone() or zone),
                       end.as_timet_with_zone(end.get_timezone() or zone), others))
        return True
    # One by one: generate_instances_sync() for all of them can show a meeting that was moved
    # out of its series at its old time.
    when = " ".join(f'(make-time "{datetime.fromtimestamp(t, timezone.utc):%Y%m%dT%H%M%SZ}")'
                    for t in (since, until))
    for event in client.get_object_list_sync(f"(occur-in-time-range? {when})", None)[1]:
        client.generate_instances_for_object_sync(event, since, until, None, came)
    return found


def main():
    import gi
    try:
        gi.require_version("ECal", "2.0")
        gi.require_version("EDataServer", "1.2")
        from gi.repository import ECal, EDataServer
    except (ValueError, ImportError):
        return MISSING
    threading.Timer(LONGEST, os._exit, (1,)).start()  # whatever a calendar waits for
    calendar = EDataServer.SOURCE_EXTENSION_CALENDAR
    clients, own = [], False
    for source in EDataServer.SourceRegistry.new_sync(None).list_enabled(calendar):
        # Those that are ticked in the computer's calendar, without the contacts' birthdays.
        extension = source.get_extension(calendar)
        if extension.get_selected() and extension.get_backend_name() != "contacts":
            client = _connect(ECal, source)
            if client:
                clients.append(client)
                own = own or source.get_uid() != "system-calendar"  # which is always there

    def tell():
        now, found = int(time.time()), set()
        for client in clients:
            try:
                found |= _times(ECal, client, now - BEHIND, now + AHEAD)
            except GLib.Error:
                pass  # the others may do
        print(json.dumps({"calendars": own or bool(found), "times": sorted(found)}), flush=True)
    def asked(client, result):
        try:
            client.refresh_finish(result)
        except GLib.Error as error:
            print("Not refreshed:", error.message, file=sys.stderr)
    tell()
    for client in clients:
        if client.check_refresh_supported():
            client.refresh(None, asked)  # it does nothing without a callback
    loop = GLib.MainLoop()
    GLib.timeout_add_seconds(REFRESH, loop.quit)
    loop.run()
    tell()
    return 0


if __name__ == "__main__":
    status = main()
    sys.stdout.flush()
    os._exit(status)  # not held up by the timer
