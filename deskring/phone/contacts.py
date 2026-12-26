"""Contacts and call history, read from the phone over Bluetooth (PBAP)."""
import base64
from dataclasses import dataclass, field
from datetime import datetime
import os
import quopri
import re
import threading
import time

from gi.repository import Gio, GLib

from .errors import error_text

OBEX = "org.bluez.obex"
MAX_PHOTO = 2_000_000  # bytes; phones send small ones


@dataclass(frozen=True)
class Contact:
    name: str
    number: str
    kind: str = ""
    photo: bytes = field(default=b"", compare=False, repr=False)


@dataclass(frozen=True)
class HistoryEntry:
    name: str
    number: str
    direction: str  # missed, received or dialed
    when: str       # ISO local time, or ""


def digits(number):
    return re.sub(r"\D", "", number)


# Country codes of one and two digits. All others have three, and begin with THREE.
ONE = ("1", "7")
TWO = ("20 27 30 31 32 33 34 36 39 40 41 43 44 45 46 47 48 49 51 52 53 54 55 56 57 58 60 61 62 "
       "63 64 65 66 81 82 84 86 90 91 92 93 94 95 98").split()
THREE = "21 22 23 24 25 26 29 35 37 38 42 50 59 67 68 69 80 85 87 88 96 97 99".split()


def _country(number):
    return next((number[:n] for n, codes in ((1, ONE), (2, TWO)) if number[:n] in codes),
                number[:3] if number[:2] in THREE else "")


def _parts(number):
    """(country code or "", the number within the country), as digits."""
    number = re.split("[,;]", number)[0]  # what follows is dialled after the answer
    found = digits(number)
    if len(found) < 7:
        return "", found
    abroad = (found if number.strip().startswith("+") else
              found[2:] if found.startswith("00") else "")
    # Text messages often come without the +. No country has numbers this long of its own,
    # except for 11 digits: Brazil's have a 9 in third place, and China's begin with 1.
    if not abroad and found[0] != "0" and (
            len(found) >= 12 or len(found) == 11 and found[0] != "1" and found[2] != "9"):
        abroad = found
    country = _country(abroad)
    own = (abroad or found)[len(country):].lstrip("0")  # the 0 is only dialled at home
    # North America dials its own code at home too, and Russia an 8
    if re.fullmatch(r"1[2-9]\d\d[2-9]\d{6}|89\d{9}", own):
        own = own[1:]
    return country, own or found


def number_key(number):
    """The same for one number however it is written: +357 99 123456 or 99123456."""
    return _parts(number)[1]


def same_number(a, b):
    """Stricter than equal keys: two countries can have the same number."""
    (country_a, own_a), (country_b, own_b) = _parts(a), _parts(b)
    return own_a == own_b and (not country_a or not country_b or country_a == country_b)


def clean_number(text):
    """What can be dialled out of what was typed or pasted; "" if nothing can. Without an
    extension, which would become a part of the number."""
    text = re.split(r"(?i);|\bext|x(?=[\s.]*\d)", text)[0]
    text = re.sub(r"[^\d+*#,]", "", text)
    text = text[:1] + text[1:].replace("+", "")
    return text if digits(text) else ""


def photo_from(value):
    """A JPEG or PNG, which GTK reads by itself. Else b"", also for a link: nothing is fetched."""
    try:
        photo = base64.b64decode(value) if len(value) <= MAX_PHOTO * 4 // 3 else b""
    except ValueError:
        return b""
    return photo if photo.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n")) else b""


def parse_vcards(text):
    """Yields {'name', 'tels': [(number, kind)], 'calls': [(direction, when)], 'photo'}."""
    lines = []
    # Long lines are folded. All at once: a photo can have thousands of them.
    for line in re.sub(r"\n[ \t]", "", text.replace("\r\n", "\n")).split("\n"):
        if lines and lines[-1].endswith("=") and "QUOTED-PRINTABLE" in lines[-1].upper():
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
            card = {"name": "", "tels": [], "calls": [], "photo": b""}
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
        elif key == "PHOTO":
            card["photo"] = photo_from(value)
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
    found = {}
    for card in parse_vcards(text):
        for number, kind in card["tels"] if card["name"] else ():
            contact = Contact(card["name"], number, kind, card["photo"])
            if contact.photo or contact not in found:  # one can be stored twice
                found[contact] = contact
    return sorted(found.values(), key=lambda c: (c.name.casefold(), c.number))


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
        self._index, self._photos = {}, {}
        for c in contacts:
            if c.photo:
                self._photos.setdefault(c.name, c.photo)
            self._index.setdefault(number_key(c.number), []).append(c)

    def starred_on_phone(self, numbers):
        return any(number_key(n) in self._starred for n in numbers)

    def name_for(self, number):
        """Matches 99123456 to +357 99 123456, but not to another country's 99123456."""
        wanted = digits(number)
        if not wanted:
            return ""

        def common(contact):
            return len(os.path.commonprefix([digits(contact.number)[::-1], wanted[::-1]]))
        matches = [c for c in self._index.get(number_key(number), [])
                   if same_number(c.number, number)]
        return max(matches, key=common).name if matches else ""

    def photo_for(self, name, number):
        """Only for a number stored under this name: anyone can send a text as "Mum"."""
        return self._photos.get(name, b"") if name in self._photos and digits(number) and any(
            c.name == name and same_number(c.number, number)
            for c in self._index.get(number_key(number), [])) else b""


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
