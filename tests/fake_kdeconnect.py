"""A stand-in for the KDE Connect app on a phone: the TLS server side, in a thread."""
import json
import os
import queue
import socket
import ssl
import threading
import time

from deskring.phone.link import own_identity


class FakeKdeConnect:
    def __init__(self, folder, port, computer_certificate, name="Test phone", version=8,
                 device=None):
        self.id, self.certificate, key = own_identity(folder)
        self.pem = os.path.join(folder, "both.pem")
        with open(self.pem, "w") as f:
            f.write(self.certificate + key)
        self.packets = queue.Queue()
        self.closed = threading.Event()
        raw = socket.create_connection(("127.0.0.1", port), 5)
        self.identity = self.packet("kdeconnect.identity", deviceId=device or self.id,
                                    deviceName=name, deviceType="phone",
                                    protocolVersion=version)
        raw.sendall(self.identity)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.maximum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.pem)
        # As Android does for a trusted device: insist on that exact certificate.
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(cadata=computer_certificate)
        self.lock = threading.Lock()
        self.context, self.raw = context, raw
        threading.Thread(target=self._run, daemon=True).start()

    @staticmethod
    def packet(kind, **body):
        return (json.dumps({"id": int(time.time() * 1000), "type": kind, "body": body})
                + "\n").encode()

    def _run(self):
        try:
            self.raw.settimeout(5)
            self.tls = self.context.wrap_socket(self.raw, server_side=True)
            self.tls.sendall(self.identity)
            self.tls.settimeout(0.05)
            buffer = b""
            while not self.closed.is_set():
                try:
                    with self.lock:
                        data = self.tls.recv(65536)
                except TimeoutError:
                    time.sleep(0.005)
                    continue
                if not data:
                    break
                buffer += data
                *lines, buffer = buffer.split(b"\n")
                for line in lines:
                    self.packets.put(json.loads(line))
        except OSError as error:
            self.error = error
        self.closed.set()
        for sock in (self.raw, getattr(self, "tls", None)):
            if sock:
                sock.close()

    def send(self, kind, **body):
        with self.lock:
            self.tls.sendall(self.packet(kind, **body))

    def close(self):
        self.closed.set()
