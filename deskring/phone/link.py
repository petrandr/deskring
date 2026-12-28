"""Encrypted link to the KDE Connect app on the phone (protocol version 8).

Deskring only ever plays one part: it announces itself over UDP, the phone connects
back over TCP and sends its identity, and Deskring then starts TLS as the client.
Nothing listens unless a phone is paired or the pairing window is open, and once a
phone is paired only that phone's certificate is accepted."""
import base64
from dataclasses import dataclass
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import time
import uuid

from gi.repository import Gio, GLib, GObject

PORTS = range(1716, 1765)
VERSION = 8
IDENTITY, PAIR = "kdeconnect.identity", "kdeconnect.pair"
NOTIFICATION = "kdeconnect.notification"
BATTERY = "kdeconnect.battery"  # the phone sends it on connecting and at every change
MAX_UNPAIRED, MAX_PAIRED = 64 * 1024, 4 * 1024 * 1024  # longest line accepted
MAX_STRANGERS = 10  # connections that are not the paired phone's
CLOCK_DIFFERENCE = 1800


@dataclass(frozen=True)
class Notification:
    id: str
    app: str
    title: str
    text: str
    time: float
    silent: bool = False
    clearable: bool = True
    reply_id: str = ""
    actions: tuple = ()

    @property
    def package(self):  # Android's key is user|package|id|tag|uid
        parts = self.id.split("|")
        return parts[1] if len(parts) > 2 else ""


def packet(kind, **body):
    return (json.dumps({"id": int(time.time() * 1000), "type": kind, "body": body})
            + "\n").encode()


def parse(line):
    """(type, body) of a packet, or None if it is not a valid one."""
    try:
        data = json.loads(line)
        kind, body = data["type"], data["body"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return (kind, body) if isinstance(kind, str) and isinstance(body, dict) else None


def _text(body, key, limit=4000):
    value = body.get(key)
    return value.replace("\0", "")[:limit] if isinstance(value, str) else ""


def notification_from(body):
    title, text = _text(body, "title", 200), _text(body, "text")
    try:
        when = int(body.get("time", 0)) / 1000
    except (ValueError, TypeError):
        when = 0
    actions = body.get("actions")
    return Notification(
        _text(body, "id"), _text(body, "appName", 100) or "Phone", title,
        text or ("" if title else _text(body, "ticker")), when or time.time(),
        body.get("silent") in (True, "true"), body.get("isClearable") is not False,
        _text(body, "requestReplyId"),
        tuple(a[:60] for a in actions if isinstance(a, str))[:4]
        if isinstance(actions, list) else ())


def _public_key(pem):
    out = subprocess.run(["openssl", "x509", "-pubkey", "-noout"], input=pem.encode(),
                         capture_output=True, check=True).stdout.decode()
    return base64.b64decode("".join(re.sub("-----.*?-----", "", out).split()))


def verification_key(pem_a, pem_b, timestamp):
    keys = sorted((_public_key(pem_a), _public_key(pem_b)), reverse=True)
    return hashlib.sha256(b"".join(keys) + str(timestamp).encode()).hexdigest()[:8].upper()


def _write_private(path, text):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(text)
    os.replace(tmp, path)


def own_identity(folder):
    """(device id, certificate and key as PEM), created on first use."""
    path = os.path.join(folder, "identity.json")
    try:
        with open(path) as f:
            data = json.load(f)
        return data["id"], data["certificate"], data["key"]
    except (OSError, ValueError, KeyError):
        pass
    device = uuid.uuid4().hex
    os.makedirs(folder, mode=0o700, exist_ok=True)
    key = os.path.join(folder, "key.tmp")
    try:
        old = os.umask(0o077)
        try:
            certificate = subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                 "ec_paramgen_curve:prime256v1", "-nodes", "-sha256", "-days", "3650",
                 "-subj", f"/O=KDE/OU=KDE Connect/CN={device}", "-keyout", key],
                capture_output=True, text=True, check=True).stdout
        finally:
            os.umask(old)
        with open(key) as f:
            private = f.read()
    finally:
        if os.path.exists(key):
            os.unlink(key)
    _write_private(path, json.dumps({"id": device, "certificate": certificate,
                                     "key": private}))
    return device, certificate, private


def _gateway():
    """The router's address, which is the phone itself when it is the hotspot."""
    try:
        with open("/proc/net/route") as f:
            for line in list(f)[1:]:
                fields = line.split()
                if fields[1] == "00000000" and fields[2] != "00000000":
                    return socket.inet_ntoa(bytes.fromhex(fields[2])[::-1])
    except (OSError, ValueError, IndexError):
        pass
    return ""


class Peer:
    """One connection. It reports to the link only after TLS and the identity check."""
    def __init__(self, link, connection):
        self.link, self.stream = link, connection
        self.battery = None  # (percentage, whether it is charging)
        self.id = self.name = self.type = self.certificate = ""
        self.address = connection.get_remote_address().get_address().to_string()
        self.ready = self.closed = False
        self.cancel = Gio.Cancellable()
        self._buffer, self._queue, self._writing = b"", [], False
        sock = connection.get_socket()
        sock.set_keepalive(True)
        for option, value in ((socket.TCP_KEEPIDLE, 15), (socket.TCP_KEEPINTVL, 5),
                              (socket.TCP_KEEPCNT, 3)):
            sock.set_option(socket.IPPROTO_TCP, option, value)
        self._deadline = GLib.timeout_add_seconds(10, self._too_slow)
        self._read(self._plain_identity)

    def _too_slow(self):
        self._deadline = 0
        self.close()
        return GLib.SOURCE_REMOVE

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self._deadline:
            GLib.source_remove(self._deadline)
            self._deadline = 0
        self.cancel.cancel()
        self.stream.close_async(GLib.PRIORITY_DEFAULT, None, None)
        self.link.lost(self)

    def _read(self, on_line):
        def done(stream, result):
            try:
                data = stream.read_bytes_finish(result).get_data()
            except GLib.Error:
                data = b""
            if self.closed:
                return
            if not data:
                return self.close()
            self._buffer += data
            while b"\n" in self._buffer and not self.closed:
                line, self._buffer = self._buffer.split(b"\n", 1)
                if line.strip() and on_line(line) is False:
                    return  # the reader was replaced
            limit = MAX_PAIRED if self.ready and self.link.is_paired_with(self) else MAX_UNPAIRED
            if len(self._buffer) > limit:
                return self.close()
            if not self.closed:
                self._read(on_line)
        self.stream.get_input_stream().read_bytes_async(
            65536, GLib.PRIORITY_DEFAULT, self.cancel, done)

    def _check_identity(self, line):
        kind, body = parse(line) or ("", {})
        if (kind != IDENTITY or not re.fullmatch("[a-zA-Z0-9_-]{32,38}", _text(body, "deviceId"))
                or body.get("protocolVersion") != VERSION):
            return None
        return body

    def _plain_identity(self, line):
        # Unencrypted, so good only for deciding whether to go on.
        body = self._check_identity(line)
        if not body or self._buffer or not self.link.may_connect(body["deviceId"]):
            self.close()
            return False
        self.id = body["deviceId"]
        tls = Gio.TlsClientConnection.new(self.stream, None)
        tls.set_database(None)
        tls.set_certificate(self.link.tls_certificate)
        # Self-signed by design: it is compared with the paired one just below.
        tls.connect("accept-certificate", lambda *_: True)

        def done(tls, result):
            try:
                tls.handshake_finish(result)
            except GLib.Error:
                return self.close()
            if self.closed:
                return
            certificate = tls.get_peer_certificate()
            if not certificate or not self.link.may_connect(self.id, certificate):
                return self.close()
            self.certificate = certificate.get_property("certificate-pem")
            self.send(self.link.identity_packet())
            self._read(self._secure_identity)
        self.stream = tls
        tls.handshake_async(GLib.PRIORITY_DEFAULT, self.cancel, done)
        return False

    def _secure_identity(self, line):
        if self.ready:
            received = parse(line)
            if received:
                self.link.received(self, *received)
            return None
        body = self._check_identity(line)
        if not body or body["deviceId"] != self.id:
            self.close()
            return False
        self.name = _text(body, "deviceName", 32) or "Phone"
        self.type = _text(body, "deviceType", 20)
        self.ready = True
        GLib.source_remove(self._deadline)
        self._deadline = 0
        self.link.arrived(self)
        return None

    def send(self, data):
        self._queue.append(data)
        if not self._writing:
            self._write()

    def _write(self):
        if self.closed or not self._queue:
            self._writing = False
            return
        self._writing = True
        data = self._queue[0]

        def done(stream, result):
            try:
                count = stream.write_bytes_finish(result)
            except GLib.Error:
                return self.close()
            self._queue[0] = data[count:]
            if not self._queue[0]:
                self._queue.pop(0)
            self._write()
        self.stream.get_output_stream().write_bytes_async(
            GLib.Bytes.new(data), GLib.PRIORITY_DEFAULT, self.cancel, done)


class PhoneLink(GObject.Object):
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "notification": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "removed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "battery": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "pairing-failed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, folder, name, udp_port=1716, targets=None):
        super().__init__()
        self.folder, self.name = folder, re.sub(r"[\"',;:.!?()\[\]<>]", " ", name)[:32]
        self.udp_port, self.targets = udp_port, targets
        self.peers = []          # every open connection
        self.pairing = None      # (peer, timestamp, key, whether the phone asked)
        self.looking = False     # the pairing window is open
        self.tcp_port = 0
        self._service = self._udp = None
        self._timer = self._pair_timer = 0
        self._last_answer = {}
        self._paired_path = os.path.join(folder, "phone.json")
        self._read_paired()
        Gio.NetworkMonitor.get_default().connect("network-changed", lambda *_: (
            self._service and GLib.timeout_add_seconds(
                2, lambda: self._announce() and False)))
        if self.paired:
            self._listen()

    def _read_paired(self):
        try:
            with open(self._paired_path) as f:
                data = json.load(f)
            self.paired = {k: str(data[k]) for k in ("id", "name", "certificate")}
            self._paired_certificate = Gio.TlsCertificate.new_from_pem(
                self.paired["certificate"], -1)
        except (OSError, ValueError, KeyError, TypeError, GLib.Error):
            self.paired = self._paired_certificate = None

    # What the app uses

    @property
    def connected(self):
        return next((p for p in self.peers if p.ready and self.is_paired_with(p)), None)

    @property
    def found(self):
        return [p for p in self.peers if p.ready and not self.is_paired_with(p)]

    def look(self, on):
        """Opens or closes this computer to phones that are not paired yet."""
        self.looking = on and not self.paired
        if self.looking:
            self._listen()
        else:
            self.cancel_pairing()
            for peer in self.found:
                peer.close()
            if not self.paired:
                self._stop()

    def request_pairing(self, peer):
        self._start_pairing(peer, int(time.time()), False)
        peer.send(packet(PAIR, pair=True, timestamp=self.pairing[1]))
        self.emit("changed")

    def accept_pairing(self):
        if self.pairing and self.pairing[3]:
            peer = self.pairing[0]
            peer.send(packet(PAIR, pair=True))
            self._finish_pairing(peer)

    def cancel_pairing(self):
        if self.pairing:
            self.pairing[0].send(packet(PAIR, pair=False))
            self._end_pairing()
            self.emit("changed")

    def unpair(self):
        peer = self.connected
        self.paired = self._paired_certificate = None
        try:
            os.unlink(self._paired_path)
        except FileNotFoundError:
            pass
        if peer:
            peer.send(packet(PAIR, pair=False))
            GLib.timeout_add(500, lambda: peer.close() and False)
        self._stop()
        self.emit("changed")

    # Several phones, of which one is used at a time. Here a phone is its Bluetooth address:
    # that is how the app knows it, and its pairing in this class has nothing to do with it.

    def _kept_path(self, phone):
        return os.path.join(self.folder, f"phone-{phone.replace(':', '')}.json")

    def switch(self, before, after):
        """Keeps the pairing of the phone used before for its return, and takes up the one
        that the other phone had."""
        self.look(False)
        if before and self.paired:
            os.replace(self._paired_path, self._kept_path(before))
        if before or not self.paired:
            try:
                os.replace(self._kept_path(after), self._paired_path)
            except FileNotFoundError:
                pass
        self._read_paired()
        for peer in list(self.peers):
            if not self.is_paired_with(peer):
                peer.close()
        self._stop()
        if self.paired:
            self._listen()
        self.emit("changed")

    def forget(self, phone):
        """The kept pairing of a phone that is not in use."""
        try:
            os.unlink(self._kept_path(phone))
        except FileNotFoundError:
            pass

    def reset(self):
        """Unpairs and drops this computer's own identity: next time it is a new device."""
        self.look(False)
        self.unpair()
        for path in glob.glob(os.path.join(glob.escape(self.folder), "phone-*.json")):
            os.unlink(path)
        try:
            os.unlink(os.path.join(self.folder, "identity.json"))
        except FileNotFoundError:
            pass

    def request_notifications(self):
        self._send("kdeconnect.notification.request", request=True)

    def dismiss(self, notification):
        self._send("kdeconnect.notification.request", cancel=notification.id)

    def reply(self, notification, message):
        return self._send("kdeconnect.notification.reply",
                          requestReplyId=notification.reply_id, message=message)

    def act(self, notification, action):
        self._send("kdeconnect.notification.action", key=notification.id, action=action)

    def _send(self, kind, **body):
        peer = self.connected
        if peer:
            peer.send(packet(kind, **body))
        return bool(peer)

    # Reaching the phone

    def identity_packet(self, **extra):
        return packet(
            IDENTITY, deviceId=self.id, deviceName=self.name, protocolVersion=VERSION,
            deviceType="laptop", incomingCapabilities=[NOTIFICATION, BATTERY],
            outgoingCapabilities=[NOTIFICATION + s for s in (".request", ".reply", ".action")],
            **extra)

    def _listen(self):
        if self._service:
            return self._announce()
        self.id, self.certificate, key = own_identity(self.folder)
        self.tls_certificate = Gio.TlsCertificate.new_from_pem(self.certificate + key, -1)
        self._service = Gio.SocketService()
        for port in PORTS:
            try:
                self._service.add_inet_port(port, None)
                self.tcp_port = port
                break
            except GLib.Error:
                continue
        self._service.connect("incoming", self._incoming)
        self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._udp.setblocking(False)
        self._udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self._udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self._udp.bind(("", self.udp_port))
        except OSError:
            pass  # cannot hear the phone's announcements, but it can hear ours
        self._udp_watch = GLib.io_add_watch(self._udp.fileno(), GLib.PRIORITY_DEFAULT,
                                            GLib.IO_IN, self._heard)
        self._ticks = 0
        self._timer = GLib.timeout_add_seconds(5, self._tick)
        self._announce()

    def _stop(self):
        if not self._service:
            return
        for peer in list(self.peers):
            if not self._last_words(peer):
                peer.close()
        self._service.stop()
        self._service.close()
        GLib.source_remove(self._udp_watch)
        self._udp.close()
        GLib.source_remove(self._timer)
        self._service = self._udp = None

    def _last_words(self, peer):
        return bool(peer._queue)  # let a "not paired any more" message out first

    def _tick(self):
        self._ticks += 1
        # A phone connects anew whenever it hears us, which would disturb its pairing.
        if not self.found and (self.looking or self._ticks % 6 == 0):
            self._announce()
        return GLib.SOURCE_CONTINUE

    def _announce(self, address=None):
        if not self._udp or self.connected:
            return
        data = self.identity_packet(tcpPort=self.tcp_port)
        for target in ([address] if address else self.targets
                       or filter(None, {"255.255.255.255", _gateway()})):
            try:
                self._udp.sendto(data, (target, self.udp_port))
            except OSError:
                pass

    def _heard(self, *_):
        try:
            data, (address, _port) = self._udp.recvfrom(65536)
        except OSError:
            return GLib.SOURCE_CONTINUE
        kind, body = parse(data) or ("", {})
        now = time.monotonic()
        # The phone has just announced itself: answer, so that it connects at once.
        device = _text(body, "deviceId")
        if (kind == IDENTITY and self.may_connect(device)
                and not any(p.ready and p.id == device for p in self.peers)
                and now - self._last_answer.get(address, -9) > 3):
            if len(self._last_answer) > 200:
                self._last_answer.clear()
            self._last_answer[address] = now
            self._announce(address)
        return GLib.SOURCE_CONTINUE

    def _incoming(self, _service, connection, _source):
        try:
            peer = Peer(self, connection)
        except GLib.Error:
            return True
        self.peers.append(peer)
        # Who fills it up makes room: the oldest one of the address that has the most.
        strangers = [p for p in self.peers if p is not peer and p is not self.connected
                     and not (self.pairing and self.pairing[0] is p)]
        if len(strangers) >= MAX_STRANGERS:
            addresses = [p.address for p in strangers]
            max(strangers, key=lambda p: addresses.count(p.address)).close()
        return True

    # What connections report

    def may_connect(self, device, certificate=None):
        if device == self.id:
            return False
        if self.paired:
            return device == self.paired["id"] and (
                certificate is None or certificate.is_same(self._paired_certificate))
        return self.looking

    def is_paired_with(self, peer):
        return bool(self.paired and peer.id == self.paired["id"]
                    and peer.certificate == self.paired["certificate"])

    def arrived(self, peer):
        if (self.pairing and self.pairing[0].id == peer.id
                and self.pairing[0].certificate == peer.certificate):
            self.pairing = (peer, *self.pairing[1:])
        for other in list(self.peers):  # the phone reconnected
            if other is not peer and other.id == peer.id and other.ready:
                other.close()
        self.emit("changed")
        if self.is_paired_with(peer):
            self.request_notifications()

    def lost(self, peer):
        if peer in self.peers:
            self.peers.remove(peer)
        if self.pairing and self.pairing[0] is peer:
            self._end_pairing()
            self.emit("pairing-failed", "The connection to the phone was lost")
        self.emit("changed")

    def received(self, peer, kind, body):
        if kind == PAIR:
            self._pair_packet(peer, body)
        elif kind == NOTIFICATION and self.is_paired_with(peer):
            if body.get("isCancel") is True:
                self.emit("removed", _text(body, "id"))
            elif _text(body, "id"):
                self.emit("notification", notification_from(body))
        elif kind == BATTERY and self.is_paired_with(peer):
            charge = body.get("currentCharge")
            known = type(charge) is int and 0 <= charge <= 100
            peer.battery = (charge, body.get("isCharging") is True) if known else None
            self.emit("battery")

    # Pairing

    def _start_pairing(self, peer, timestamp, asked):
        self._end_pairing()
        key = verification_key(self.certificate, peer.certificate, timestamp)
        self.pairing = (peer, timestamp, key, asked)

        def expired():
            self._pair_timer = 0
            self.pairing[0].send(packet(PAIR, pair=False))
            self.pairing = None
            self.emit("pairing-failed", "Pairing took too long")
            self.emit("changed")
            return GLib.SOURCE_REMOVE
        self._pair_timer = GLib.timeout_add_seconds(25 if asked else 30, expired)

    def _end_pairing(self):
        self.pairing = None
        if self._pair_timer:
            GLib.source_remove(self._pair_timer)
            self._pair_timer = 0

    def _pair_packet(self, peer, body):
        wants = body.get("pair") is True
        mine = self.pairing and self.pairing[0] is peer
        if self.is_paired_with(peer):
            # It dropped the pairing; if it wants a new one, that starts from scratch.
            self.unpair()
        elif not wants:
            if mine:
                self._end_pairing()
                self.emit("pairing-failed", "Declined on the phone")
                self.emit("changed")
        elif mine and not self.pairing[3]:
            self._finish_pairing(peer)
        elif not self.pairing and self.looking:
            timestamp = body.get("timestamp")
            if type(timestamp) is not int or abs(time.time() - timestamp) > CLOCK_DIFFERENCE:
                peer.send(packet(PAIR, pair=False))
                self.emit("pairing-failed", "The phone's clock differs from this computer's")
                return
            self._start_pairing(peer, timestamp, True)
            self.emit("changed")

    def _finish_pairing(self, peer):
        self._end_pairing()
        self.paired = {"id": peer.id, "name": peer.name, "certificate": peer.certificate}
        self._paired_certificate = Gio.TlsCertificate.new_from_pem(peer.certificate, -1)
        _write_private(self._paired_path, json.dumps(self.paired))
        self.looking = False
        for other in self.found:
            other.close()
        self.emit("changed")
        self.request_notifications()


def available():
    return bool(shutil.which("openssl")) and Gio.TlsBackend.get_default().supports_tls()
