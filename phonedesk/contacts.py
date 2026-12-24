"""Contacts and call history, read from the phone over Bluetooth (PBAP)."""
from dataclasses import dataclass
from datetime import datetime
import os
import quopri
import re
import threading
import time

from gi.repository import Gio, GLib

from .errors import error_text

OBEX = "org.bluez.obex"


@dataclass(frozen=True)
class Contact:
    name: str
    number: str
    kind: str = ""


@dataclass(frozen=True)
class HistoryEntry:
    name: str
    number: str
    direction: str  # missed, received or dialed
    when: str       # ISO local time, or ""


def digits(number):
    return re.sub(r"\D", "", number)


def number_key(number):
    """The same for one number however it is written: +357 99 123456 or 99123456."""
    return digits(number)[-8:]


def clean_number(text):
    """What can be dialled out of what was typed or pasted; "" if nothing can."""
    text = re.sub(r"[^\d+*#,]", "", text)
    text = text[:1] + text[1:].replace("+", "")
    return text if digits(text) else ""


def parse_vcards(text):
    """Yields {'name', 'tels': [(number, kind)], 'calls': [(direction, when)]}."""
    lines = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        elif lines and lines[-1].endswith("=") and "QUOTED-PRINTABLE" in lines[-1].upper():
            lines[-1] = lines[-1][:-1] + line
        else:
            lines.append(line)
    card = None
    for line in lines:
        head, sep, value = line.partition(":")
        if not sep:
            continue
        key, *params = head.split(";")
        key = key.split(".")[-1].upper()
        params = [p.upper() for p in params]
        if any("QUOTED-PRINTABLE" in p for p in params):
            value = quopri.decodestring(value.encode()).decode("utf-8", "replace")
        value = value.strip()
        if key == "BEGIN":
            card = {"name": "", "tels": [], "calls": []}
        elif card is None:
            continue
        elif key == "END":
            yield card
            card = None
        elif key == "FN" and value:
            card["name"] = re.sub(r"\\(.)", r"\1", value)
        elif key == "N" and not card["name"]:
            parts = [re.sub(r"\\(.)", r"\1", p) for p in re.split(r"(?<!\\);", value)]
            card["name"] = " ".join(p for p in [*parts[1:2], *parts[:1]] if p)
        elif key == "TEL" and value:
            kinds = {t for p in params for t in re.sub(r"^TYPE=", "", p).split(",")}
            kind = next((label for tag, label in (
                ("CELL", "Mobile"), ("WORK", "Work"), ("HOME", "Home")) if tag in kinds), "")
            card["tels"].append((value, kind))
        elif key == "X-IRMC-CALL-DATETIME":
            kinds = " ".join(params)
            direction = next((d for d in ("missed", "received", "dialed")
                              if d.upper() in kinds), "received")
            try:
                when = datetime.strptime(value[:15], "%Y%m%dT%H%M%S").isoformat()
            except ValueError:
                when = ""
            card["calls"].append((direction, when))


def contacts_from(text):
    found = {Contact(c["name"], number, kind)
             for c in parse_vcards(text) if c["name"] for number, kind in c["tels"]}
    return sorted(found, key=lambda c: (c.name.casefold(), c.number))


def history_from(text):
    entries = [HistoryEntry(c["name"], c["tels"][0][0] if c["tels"] else "", *call)
               for c in parse_vcards(text) for call in c["calls"]]
    return sorted(entries, key=lambda e: e.when, reverse=True)


class ContactBook:
    """Kept in memory only: the phone sends it again on every connection."""
    def __init__(self):
        self.set([], [])

    def set(self, contacts, history, starred=()):
        """starred: the numbers of the contacts starred on the phone"""
        self.contacts, self.history, self.starred = contacts, history, starred
        self._starred = {number_key(n) for n in starred}
        self._index = {}
        for c in contacts:
            self._index.setdefault(number_key(c.number), []).append(c)

    def starred_on_phone(self, numbers):
        return any(number_key(n) in self._starred for n in numbers)

    def name_for(self, number):
        """Matches 99123456 to +357 99 123456; short numbers must match exactly."""
        wanted = digits(number)
        if not wanted:
            return ""

        def common(contact):
            return len(os.path.commonprefix([digits(contact.number)[::-1], wanted[::-1]]))
        matches = self._index.get(number_key(wanted), [])
        return max(matches, key=common).name if matches else ""


def sync(bus, address, done):
    """Downloads in a thread, then calls done(contacts, history, starred, error) in the
    main loop. history and starred are None if the phone shared its contacts but not those."""
    def call(path, iface, method, args=None, timeout=20000):
        return bus.call_sync(OBEX, path, iface, method, args, None,
                             Gio.DBusCallFlags.NONE, timeout, None).unpack()

    def pull(session, book):
        phonebook = "org.bluez.obex.PhonebookAccess1"
        call(session, phonebook, "Select", GLib.Variant("(ss)", ("int", book)))
        transfer, props = call(session, phonebook, "PullAll", GLib.Variant(
            "(sa{sv})", ("", {"Format": GLib.Variant("s", "vcard30")})))
        filename = props["Filename"]
        try:
            deadline = time.monotonic() + 120
            while True:
                try:
                    status = call(transfer, "org.freedesktop.DBus.Properties", "Get",
                                  GLib.Variant("(ss)", ("org.bluez.obex.Transfer1",
                                                        "Status")))[0]
                except GLib.Error:
                    status = "complete"  # obexd drops the object once it is finished
                if status == "complete":
                    break
                if status == "error" or time.monotonic() > deadline:
                    raise RuntimeError("The phone stopped sending its contacts")
                time.sleep(0.2)
            with open(filename, encoding="utf-8", errors="replace") as f:
                return f.read()
        finally:
            try:
                os.unlink(filename)
            except OSError:
                pass

    def work():
        session = None
        contacts, history, starred, error = None, None, None, ""
        try:
            # Long timeout: the phone may be asking its owner for permission.
            session, = call("/org/bluez/obex", "org.bluez.obex.Client1", "CreateSession",
                            GLib.Variant("(sa{sv})", (address, {
                                "Target": GLib.Variant("s", "pbap")})), 60000)
            contacts = contacts_from(pull(session, "pb"))
            try:
                history = history_from(pull(session, "cch"))
            except (GLib.Error, OSError, RuntimeError):
                pass
            try:
                starred = [c.number for c in contacts_from(pull(session, "fav"))]
            except (GLib.Error, OSError, RuntimeError):
                pass
        except (GLib.Error, OSError, RuntimeError, KeyError) as e:
            error = error_text(e)
        finally:
            if session:
                try:
                    call("/org/bluez/obex", "org.bluez.obex.Client1", "RemoveSession",
                         GLib.Variant("(o)", (session,)))
                except GLib.Error:
                    pass
        GLib.idle_add(lambda: done(contacts, history, starred, error) and False)

    threading.Thread(target=work, daemon=True).start()
