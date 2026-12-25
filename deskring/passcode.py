"""The app passcode. Only a salted scrypt hash is stored, never the passcode."""
import hashlib
import hmac
import json
import os
import time

MIN_LENGTH = 4
FREE_TRIES = 5
MAX_WAIT = 900


def _now():
    """Unlike the time of day, this cannot be moved forward to skip a wait."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def _boot():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return ""


def _hash(text, salt):
    return hashlib.scrypt(text.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)


class Passcode:
    def __init__(self, path, clock=_now, boot=None):
        self.path, self._clock = path, clock
        self._boot = _boot() if boot is None else boot
        self._data = None
        try:
            with open(path) as f:
                data = json.load(f)
            self._data = {"salt": bytes.fromhex(data["salt"]).hex(),
                          "hash": bytes.fromhex(data["hash"]).hex(),
                          "failures": int(data["failures"]), "until": float(data["until"]),
                          "wait": float(data.get("wait", 0)), "boot": self._boot}
            if data.get("boot") != self._boot:  # the clock began anew, and so does the wait
                self._data["until"] = self._data["wait"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            # Damaged is not the same as absent: stay locked, and match nothing.
            self._data = {"salt": "", "hash": "", "failures": 0, "until": 0,
                          "wait": 0, "boot": self._boot}

    @property
    def is_set(self):
        return self._data is not None

    def wait(self):
        """Seconds until another try is allowed."""
        if not self._data:
            return 0
        return max(0, min(MAX_WAIT, round(self._data["until"] - self._clock())))

    def check(self, text):
        if not self._data:
            return True
        if self.wait():
            return False
        salt = bytes.fromhex(self._data["salt"])
        right = hmac.compare_digest(_hash(text, salt).hex(), self._data["hash"])
        if right:
            changed = self._data["failures"] > 0
            self._data.update(failures=0, until=0, wait=0)
        else:
            changed = True
            self._data["failures"] += 1
            extra = self._data["failures"] - FREE_TRIES
            if extra >= 0:
                self._data["wait"] = min(MAX_WAIT, 30 * 2 ** min(extra, 10))
                self._data["until"] = self._clock() + self._data["wait"]
        if changed:
            try:
                self._save(self._data)
            except OSError:
                pass  # a full disk must not lock the user out
        return right

    def set(self, text):
        if len(text) < MIN_LENGTH:
            raise ValueError(f"Use at least {MIN_LENGTH} characters")
        salt = os.urandom(16)
        data = {"salt": salt.hex(), "hash": _hash(text, salt).hex(),
                "failures": 0, "until": 0, "wait": 0, "boot": self._boot}
        self._save(data)
        self._data = data

    def remove(self):
        self._data = None
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass

    def _save(self, data):
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        tmp = self.path + ".tmp"
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)
