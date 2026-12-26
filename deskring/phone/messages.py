"""The phone's text messages, over Bluetooth (MAP, through BlueZ's obexd).

They are kept in memory only. One session stays open while the phone is connected, so
that the phone can report new messages; everything asked of it runs in a thread."""
from dataclasses import dataclass, replace
from datetime import datetime
import os
import queue
import re
import tempfile
import threading
import time

from gi.repository import Gio, GLib, GObject

from .contacts import OBEX, digits, number_key
from .errors import error_text

ACCESS, MESSAGE = OBEX + ".MessageAccess1", OBEX + ".Message1"
PROPERTIES = "org.freedesktop.DBus.Properties"
FIRST, LATER = 200, 25        # messages of each folder to ask for: in all, and to begin with
STEP = 50
CUT = 250                     # bytes: a listed text this long may be only the beginning
POLL_SECONDS = 60             # until the phone has reported a message by itself...
QUIET_POLL_SECONDS = 300      # ...and then
MOST_POLL_SECONDS = 900       # while it does not answer
READ_AT_ONCE = 30
COMPLETED = 60                # recent messages whose emojis are asked for in advance


@dataclass(frozen=True)
class Message:
    id: str
    address: str  # the other person's
    name: str     # as the phone knows them
    text: str
    when: str     # ISO local time
    mine: bool
    read: bool = True
    picture: bool = False
    cut: bool = False
    state: str = ""  # "sending", or "passed" once the phone has it

    @property
    def long(self):
        return len(self.text.encode()) >= CUT

    @property
    def gaps(self):
        """The phone left something out in the middle: emojis or line breaks."""
        return self.cut and not self.long


def conversation_key(address):
    """One for each person, however the number is written. Companies send from names."""
    if re.fullmatch(r"[+\d\s()./-]+", address) and digits(address):
        return number_key(address)
    return address.strip().casefold()


def can_reply(address):
    return bool(re.fullmatch(r"\+?[\d\s()./-]{2,}", address.strip()))


def _listed(text):
    """What stays of a text in every phone's list: Android leaves out emojis and line breaks."""
    return "".join(re.sub("[\U00010000-\U0010ffff]", "", text).split())


def message_from(path, props, mine):
    side = "Recipient" if mine else "Sender"
    text = props.get("Subject", "")
    try:
        when = datetime.strptime(props.get("Timestamp", "")[:15], "%Y%m%dT%H%M%S").isoformat()
    except ValueError:
        when = ""
    kind = props.get("Type", "").lower()
    # Size counts as Java does, where an emoji is two. A phone that counts bytes instead
    # only has more texts asked for than needed.
    gaps = kind.startswith("sms") and props.get("Size", 0) > len(text.encode("utf-16-le")) // 2
    return Message(path, props.get(side + "Address") or props.get(side, ""),
                   props.get(side, ""), text, when, mine, bool(props.get("Read", True)) or mine,
                   kind == "mms", gaps or len(text.encode()) >= CUT)


def bmessage(number, text):
    """A text message in the format that phones take."""
    text = re.sub(r"\r\n|\r|\n", "\r\n", text)
    text = re.sub(r"^(/*END:MSG)", r"/\1", text, flags=re.M)  # not the end yet
    body = f"BEGIN:MSG\r\n{text}\r\nEND:MSG\r\n"
    return ("BEGIN:BMSG\r\nVERSION:1.0\r\nSTATUS:READ\r\nTYPE:SMS_GSM\r\n"
            "FOLDER:telecom/msg/outbox\r\nBEGIN:BENV\r\nBEGIN:VCARD\r\nVERSION:2.1\r\n"
            f"N:\r\nTEL:{number}\r\nEND:VCARD\r\nBEGIN:BBODY\r\nCHARSET:UTF-8\r\n"
            f"LENGTH:{len(body.encode())}\r\n{body}END:BBODY\r\nEND:BENV\r\n"
            "END:BMSG\r\n").encode()


def text_of(data):
    """The text in a message in that format."""
    parts = re.findall(rb"BEGIN:MSG\r?\n(.*?)\r?\nEND:MSG\r?\n", data, re.S)
    text = b"\n".join(parts).decode("utf-8", "replace").replace("\r\n", "\n")
    return re.sub(r"^/(/*END:MSG)", r"\1", text, flags=re.M)


@dataclass(frozen=True)
class Conversation:
    key: str
    address: str
    name: str
    messages: tuple  # oldest first

    @property
    def last(self):
        return self.messages[-1]

    @property
    def unread(self):
        return [m for m in self.messages if not m.read]


def conversations_from(messages):
    """Newest first."""
    groups = {}
    for message in sorted(messages, key=lambda m: m.when):
        groups.setdefault(conversation_key(message.address), []).append(message)
    found = [Conversation(key, m[-1].address, next((x.name for x in reversed(m) if x.name), ""),
                          tuple(m)) for key, m in groups.items() if key]
    return sorted(found, key=lambda c: c.last.when, reverse=True)


class Phone:
    """The session with the phone. Its methods block and run in the thread."""
    def __init__(self, bus):
        self.bus, self.address, self.session = bus, "", ""

    def call(self, path, interface, method, args=None, timeout=30000):
        return self.bus.call_sync(OBEX, path, interface, method, args, None,
                                  Gio.DBusCallFlags.NONE, timeout, None).unpack()

    def open(self, address):
        self.close()
        # Long timeout: the phone may be asking its owner for permission.
        session, = self.call("/org/bluez/obex", OBEX + ".Client1", "CreateSession",
                             GLib.Variant("(sa{sv})", (address, {
                                 "Target": GLib.Variant("s", "map")})), 60000)
        self.address, self.session = address, session
        self.call(session, ACCESS, "SetFolder", GLib.Variant("(s)", ("/telecom/msg",)))

    def close(self):
        session, self.session = self.session, ""
        if session:
            try:
                self.call("/org/bluez/obex", OBEX + ".Client1", "RemoveSession",
                          GLib.Variant("(o)", (session,)), 5000)
            except GLib.Error:
                pass

    def ensure(self, address):
        """The phone may have ended the session; it does not ask its owner again."""
        try:
            if self.session and self.address == address:
                self.call(self.session, PROPERTIES, "Get", GLib.Variant(
                    "(ss)", (OBEX + ".Session1", "Destination")), 5000)
                return
        except GLib.Error:
            self.session = ""
        self.open(address)

    def listing(self, folder, count, offset=0):
        found, = self.call(self.session, ACCESS, "ListMessages", GLib.Variant(
            "(sa{sv})", (folder, {"MaxCount": GLib.Variant("q", count),
                                  "Offset": GLib.Variant("q", offset),
                                  "SubjectLength": GLib.Variant("y", 255)})))
        return [message_from(path, props, folder == "sent") for path, props in found.items()]

    def _finish(self, transfer):
        deadline = time.monotonic() + 60
        while True:
            try:
                status, = self.call(transfer, PROPERTIES, "Get", GLib.Variant(
                    "(ss)", (OBEX + ".Transfer1", "Status")), 5000)
            except GLib.Error:
                return  # obexd drops the object once it is finished
            if status == "complete":
                return
            if status == "error" or time.monotonic() > deadline:
                raise RuntimeError("The phone did not take it" if status == "error"
                                   else "The phone did not answer")
            time.sleep(0.05)

    @staticmethod
    def _file(data=b""):
        """In memory, not on disk, and only for this user."""
        folder = os.path.join(GLib.get_user_runtime_dir(), "deskring")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        handle, path = tempfile.mkstemp(dir=folder, prefix="message")
        with os.fdopen(handle, "wb") as f:
            f.write(data)
        return path

    def text(self, message_id):
        path = self._file()
        try:
            transfer, _props = self.call(message_id, MESSAGE, "Get",
                                         GLib.Variant("(sb)", (path, False)))
            self._finish(transfer)
            with open(path, "rb") as f:
                return text_of(f.read())
        finally:
            os.unlink(path)

    def mark_read(self, message_id):
        self.call(message_id, PROPERTIES, "Set", GLib.Variant(
            "(ssv)", (MESSAGE, "Read", GLib.Variant("b", True))))

    def send(self, number, text):
        path = self._file(bmessage(number, text))
        try:
            transfer, _props = self.call(self.session, ACCESS, "PushMessage", GLib.Variant(
                "(ssa{sv})", (path, "outbox", {})))
            self._finish(transfer)
        finally:
            os.unlink(path)


class Messages(GObject.Object):
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "arrived": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, bus, busy=lambda: False):
        """busy() tells when the phone is better left alone, as in a call."""
        super().__init__()
        self.bus, self._busy = bus, busy
        self.state = "off"  # or loading, ready, failed
        self.address = ""
        self.found = {}     # id -> Message
        self._sent = 0
        self._sending = {}  # id -> whom to tell if the phone leaves meanwhile
        self._round = 0     # answers to earlier rounds are not wanted any more
        self._asked = set()  # ids whose whole text was asked for
        self._heard, self._heard_timer = set(), 0
        self._reports = False
        self._refreshing = False
        self._last = 0
        self._complete_list = False  # the older messages are there too
        self._soon = 0
        self._failures = 0  # refreshes in a row that the phone did not answer
        if bus:
            self._phone, self._jobs = Phone(bus), queue.SimpleQueue()
            bus.signal_subscribe(OBEX, "org.freedesktop.DBus.ObjectManager", "InterfacesAdded",
                                 None, None, Gio.DBusSignalFlags.NONE, self._added)
            threading.Thread(target=self._work, daemon=True).start()
            GLib.timeout_add_seconds(20, self._poll)

    def _work(self):
        while True:
            job, on_done, round_ = self._jobs.get()
            value, error = None, ""
            try:
                value = job(self._phone)
            except (GLib.Error, OSError, RuntimeError, ValueError) as e:
                error = error_text(e) or "The phone did not answer"

            def answer(on_done=on_done, value=value, error=error, round_=round_):
                if on_done and round_ == self._round:
                    on_done(value, error)
                return GLib.SOURCE_REMOVE
            GLib.idle_add(answer)

    def _ask(self, job, on_done=None):
        self._jobs.put((job, on_done, self._round))

    def _set_state(self, state):
        self.state = state
        self.emit("changed")

    @property
    def conversations(self):
        return conversations_from(self.found.values())

    # Loading

    def open(self, address, again=False):
        """Loads the messages of a phone that has just connected. If it refused, only
        again=True asks once more: its owner would get a question each time."""
        if not self.bus or address == self.address and (
                self.state in ("loading", "ready") or self.state == "failed" and not again):
            return
        if address != self.address:
            self.found = {}
        self._round += 1
        self.address, self._refreshing, self._reports = address, False, False
        self._asked, self._failures, self._complete_list = set(), 0, False
        self._set_state("loading")
        self._ask(lambda phone: phone.open(address))

        def both(phone):
            if not phone.session:
                self._refused()
            return phone.listing("inbox", LATER), phone.listing("sent", LATER)

        def loaded(value, error):
            if error:
                return self._set_state("failed")
            self._merge("inbox", value[0])
            self._merge("sent", value[1])
            self._last = time.monotonic()
            self._set_state("ready")
            self._complete_recent()
            self._load_older()
        self._ask(both, loaded)

    def _load_older(self):
        """The newest messages are there at once. The rest takes a phone many seconds, so it is
        asked for in steps, between which other things get their turn, and shown in one go."""
        self._refreshing, address = True, self.address
        newest = max((m.when for m in self.found.values() if not m.state), default="")
        found = {"inbox": [], "sent": []}

        def ask(folder, offset):
            def step(phone):
                phone.ensure(address)
                return phone.listing(folder, STEP, offset)

            def done(messages, error):
                if error:
                    self._refreshing, self._last = False, time.monotonic()
                    self._failures += 1
                    return  # the next refresh tries again
                found[folder] += messages
                if len(messages) == STEP and offset + STEP < FIRST:
                    ask(folder, offset + STEP)
                elif folder == "inbox":
                    ask("sent", 0)
                else:
                    self._complete_list = True
                    self._refreshed(found["inbox"], found["sent"], newest)
            self._ask(step, done)
        ask("inbox", 0)

    def _refreshed(self, inbox, sent, newest=None):
        """newest: when the last known message came, if older ones may be among these."""
        self._refreshing, self._last, self._failures = False, time.monotonic(), 0
        known = set(self.found)
        self._merge("inbox", inbox)
        self._merge("sent", sent)
        self.emit("changed")
        for message in sorted(inbox, key=lambda m: m.when):
            if message.id not in known and not message.read and (
                    newest is None or message.when > newest):
                if message.gaps:  # it is announced with its emojis
                    self._complete(message, self._announce)
                else:
                    self._announce(message.id)
        self._complete_recent()

    @staticmethod
    def _refused():
        raise RuntimeError("The phone does not share its messages")

    def close(self, forget=False):
        """The phone left. What was loaded can still be read, unless forget."""
        if not self.bus:
            return
        self._round += 1
        if forget:
            self.found, self.address = {}, ""
        else:
            self.found = {i: m for i, m in self.found.items() if m.state != "sending"}
        self._ask(lambda phone: phone.close())
        self._refreshing = False
        sending, self._sending = self._sending, {}
        self._set_state("off")
        for on_error in sending.values():
            if not forget:
                on_error("The phone disconnected. Check on the phone whether it was sent")

    def refresh(self):
        if self.state != "ready" or self._refreshing:
            return
        if not self._complete_list:
            return self._load_older()
        self._refreshing, address, stuck = True, self.address, self._failures > 1

        def both(phone):
            if stuck:
                phone.open(address)
            else:
                phone.ensure(address)
            return phone.listing("inbox", LATER), phone.listing("sent", LATER)

        def done(value, error):
            if error:  # it did share them before, so it is asked again, less and less often
                self._refreshing, self._last = False, time.monotonic()
                self._failures += 1
                return
            self._refreshed(*value)
        self._ask(both, done)

    def _announce(self, message_id):
        if message_id in self.found:
            self.emit("arrived", self.found[message_id])

    def _complete(self, message, then=lambda _id: None):
        """Loads what the list left out of a message, and calls then(id) in any case."""
        self._asked.add(message.id)

        def whole(text, error):
            if error:
                self._asked.discard(message.id)
            elif text and message.id in self.found:
                self.found[message.id] = replace(self.found[message.id], text=text, cut=False)
                self._changed_soon()
            then(message.id)
        self._ask(lambda phone: phone.text(message.id), whole)

    def _complete_recent(self):
        """Those at the top of the list first, then the others, before anyone opens them."""
        last = [c.last for c in self.conversations]
        rest = sorted(self.found.values(), key=lambda m: m.when, reverse=True)
        wanted = {m.id: m for m in last + rest if m.gaps and m.id not in self._asked}
        for message in list(wanted.values())[:COMPLETED]:
            self._complete(message)

    def _changed_soon(self):
        """Many answers in a row become one change on the screen."""
        def changed():
            self._soon = 0
            self.emit("changed")
            return GLib.SOURCE_REMOVE
        self._soon = self._soon or GLib.timeout_add(300, changed)

    def _merge(self, folder, messages):
        mine, listed = folder == "sent", {m.id: m for m in messages}
        # The list goes back to here. One without a time does not tell how far.
        since = min((m.when for m in messages if m.when), default="9999" if messages else "")
        kept = {}
        for i, m in self.found.items():
            if m.state:
                # One of ours shows up in the list once the phone has sent it.
                if mine and any(n.id not in self.found and _listed(n.text)[:100] == _listed(
                        m.text)[:100] and conversation_key(n.address) == conversation_key(m.address)
                        for n in messages):
                    continue
            elif m.mine == mine and m.when > since and i not in listed:
                continue  # deleted on the phone
            kept[i] = m
        for i, m in listed.items():
            old = kept.get(i)
            if old:  # what was found out here stays
                m = replace(m, read=m.read or old.read, **(
                    {"text": old.text, "cut": False} if m.cut and not old.cut else {}))
            kept[i] = m
        self.found = kept

    def _poll(self):
        wait = QUIET_POLL_SECONDS if self._reports else POLL_SECONDS
        wait = min(wait * 2 ** min(self._failures, 5), MOST_POLL_SECONDS)
        if time.monotonic() - self._last >= wait - 5 and not self._busy():
            self.refresh()
        return GLib.SOURCE_CONTINUE

    def _added(self, _bus, _sender, _path, _interface, _signal, args):
        path, interfaces = args.unpack()
        if MESSAGE in interfaces and self.state == "ready":
            self._heard.add(path)
            if not self._heard_timer:
                self._heard_timer = GLib.timeout_add(700, self._listen)

    def _listen(self):
        """Listing messages announces them too; only one that is new came from the phone."""
        if self._refreshing:
            return GLib.SOURCE_CONTINUE
        self._heard_timer, heard = 0, self._heard
        self._heard = set()
        if heard - set(self.found):
            self._reports = True
            self.refresh()
        return GLib.SOURCE_REMOVE

    # Reading and writing

    def read(self, conversation, mark=True):
        """Loads what was cut off, and marks the messages as read, on the phone too."""
        if self.state != "ready":
            return
        for message in reversed(conversation.messages[-100:]):
            if message.cut and message.id not in self._asked:
                self._complete(message)
        unread = conversation.unread[-READ_AT_ONCE:] if mark else []
        for message in unread:
            self.found[message.id] = replace(message, read=True)
            self._ask(lambda phone, i=message.id: phone.mark_read(i))
        if unread:
            self.emit("changed")

    def read_all(self, on_done):
        """Marks everything as read, on the phone too. Calls on_done(how many failed)."""
        unread = [m for m in self.found.values() if not m.read]
        if self.state != "ready" or not unread:
            return
        answers = []

        def answered(error, message):
            answers.append(bool(error))
            now = self.found.get(message.id)
            if error and now:
                self.found[message.id] = replace(now, read=False)
            if len(answers) == len(unread):
                self.emit("changed")
                on_done(sum(answers))
        for message in unread:
            self.found[message.id] = replace(message, read=True)
            self._ask(lambda phone, i=message.id: phone.mark_read(i),
                      lambda _value, error, m=message: answered(error, m))
        self.emit("changed")

    def send(self, address, text, on_error, on_sent=lambda: None):
        """Calls on_error(text) if the phone did not take it, else on_sent()."""
        if self.state != "ready":
            return on_error("Your phone is not connected")
        self._sent += 1
        key, phone_address = f"sending{self._sent}", self.address
        self.found[key] = Message(key, address, "", text,
                                  datetime.now().isoformat(timespec="seconds"), True,
                                  state="sending")
        self._sending[key] = on_error
        self.emit("changed")

        def push(phone):
            phone.ensure(phone_address)
            phone.send(re.sub(r"[^\d+]", "", address), text)

        def done(_value, error):
            self._sending.pop(key, None)
            if error:
                self.found.pop(key, None)
                self.emit("changed")
                return on_error(error)
            if key in self.found:
                self.found[key] = replace(self.found[key], state="passed")
            self.emit("changed")
            on_sent()
            for seconds in (2, 10):  # if the phone does not report it
                GLib.timeout_add_seconds(seconds, lambda: self.refresh() and False)
        self._ask(push, done)
