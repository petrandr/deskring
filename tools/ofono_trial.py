#!/usr/bin/env python3
"""Can PhoneDesk's calls work on Ubuntu 24.04, through oFono? One file, for that laptop.

    python3 ofono_trial.py         sets oFono up, then tries a call each way
    python3 ofono_trial.py call    tries the calls again
    python3 ofono_trial.py undo    puts everything back

The report has no names, numbers or Bluetooth addresses. It is shown and saved as
~/phonedesk-trial-report.txt; nothing is sent anywhere."""
import getpass
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, ".local/state/phonedesk-trial.json")
REPORT = os.path.join(HOME, "phonedesk-trial-report.txt")
SOUND = os.path.join(HOME, ".config/wireplumber/bluetooth.lua.d/51-phonedesk-trial.lua")
SERVICE = "/etc/systemd/system/ofono.service.d/phonedesk-trial.conf"
POLICY = "/etc/dbus-1/system.d/phonedesk-trial.conf"
OFONO, MODEM = "org.ofono", "org.ofono.Modem"
CALLS, CALL = "org.ofono.VoiceCallManager", "org.ofono.VoiceCall"
WAIT = 120  # seconds, for the phone and for a call

SOUND_TEXT = 'bluez_monitor.properties["bluez5.hfphsp-backend"] = "ofono"\n'
# Without udevng, oFono leaves the laptop's own mobile modem to ModemManager.
SERVICE_TEXT = """[Service]
ExecStart=
ExecStart=/usr/sbin/ofonod -n --noplugin=udevng
"""
# oFono's own rules let only root in.
POLICY_TEXT = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <policy user="%s">
    <allow send_destination="org.ofono"/>
  </policy>
</busconfig>
"""
lines = []


def mask(text):
    text = re.sub(r"(?:[0-9A-Fa-f]{2}[:_-]){5}[0-9A-Fa-f]{2}", "(address)", str(text))
    return re.sub(r"\+?\d{6,}", "(number)", text)


def report(result, text):
    line = mask(f"{result:<5} {text}")
    lines.append(line)
    print(line, flush=True)


def ask(text):
    return input(f"\n>>> {text} ").strip()


def yes(text):
    while True:
        answer = ask(text + " [y/n]").lower()
        if answer[:1] in ("y", "n"):
            return answer[0] == "y"


def run(*args, text=None):
    done = subprocess.run(args, input=text, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT)
    if done.returncode:
        raise RuntimeError(f"{' '.join(args[:4])} failed: {done.stdout.strip()[-400:]}")
    return done.stdout


def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# Set up and undo

def check_computer():
    system = platform.freedesktop_os_release()
    if (system.get("ID"), system.get("VERSION_ID")) != ("ubuntu", "24.04"):
        sys.exit("This trial is only for Ubuntu 24.04. Nothing was changed.")
    if os.geteuid() == 0:
        sys.exit("Run it as yourself, without sudo. It asks for the password when needed.")
    missing = [c for c in ("pw-dump", "wireplumber", "bluetoothctl") if not shutil.which(c)]
    if missing:
        sys.exit(f"Not found: {', '.join(missing)}. Nothing was changed.")


def restart_sound():
    run("systemctl", "--user", "restart", "wireplumber")


def set_up():
    if shutil.which("ofonod") or os.path.exists("/usr/sbin/ofonod"):
        sys.exit("oFono is already installed here, so this trial could disturb something "
                 "that uses it. Nothing was changed.")
    print("Checking what would be installed…")
    try:
        run("sudo", "apt-get", "update")
    except RuntimeError:
        pass  # some other source may be out of reach; installing tells
    plan = run("apt-get", "install", "-s", "--no-install-recommends", "ofono")
    # New ones only: "Inst name [old] (new)" is an update of one that must stay.
    packages = re.findall(r"^Inst (\S+) \(", plan, re.M)
    if "ofono" not in packages:
        sys.exit("Ubuntu does not offer oFono here. Nothing was changed.")
    removed = re.findall(r"^Remv (\S+)", plan, re.M)
    if removed:
        sys.exit(f"That would remove {', '.join(removed)}, so it stops here. "
                 "Nothing was changed.")
    print(f"""
This will:
  - install {', '.join(packages)}
  - add {SERVICE}
  - add {POLICY}
  - add {SOUND}
  - restart the sound service, so sound stops for a moment

Until you undo it, microphones of Bluetooth headsets may not work on this laptop.
To undo:  python3 {os.path.abspath(__file__)} undo""")
    if not yes("Go ahead?"):
        sys.exit("Nothing was changed.")
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:  # first, so that undo works if a step below fails
        json.dump({"packages": packages, "ready": False}, f)
    # Before installing, as the service starts at once.
    for path, text in ((SERVICE, SERVICE_TEXT), (POLICY, POLICY_TEXT % getpass.getuser())):
        run("sudo", "mkdir", "-p", os.path.dirname(path))
        run("sudo", "tee", path, text=text)
    run("sudo", "apt-get", "install", "-y", "--no-install-recommends", "ofono")
    os.makedirs(os.path.dirname(SOUND), exist_ok=True)
    with open(SOUND, "w") as f:
        f.write(SOUND_TEXT)
    # The sound service must let go of calls before oFono can take them.
    run("systemctl", "--user", "stop", "wireplumber")
    try:
        run("sudo", "systemctl", "daemon-reload")
        run("sudo", "systemctl", "reload", "dbus")
        run("sudo", "systemctl", "restart", "ofono")
        time.sleep(2)
    finally:
        restart_sound()
    time.sleep(3)
    with open(STATE, "w") as f:
        json.dump({"packages": packages, "ready": True}, f)
    print("\nSet up.")


def undo():
    state = load()
    if state is None:
        sys.exit("There is nothing to undo.")
    problems = []

    def attempt(*args):
        try:
            run(*args)
        except RuntimeError as e:
            problems.append(str(e))
    if os.path.exists(SOUND):
        os.unlink(SOUND)
    if os.path.exists("/usr/sbin/ofonod"):
        # Only what the trial installed.
        attempt("sudo", "apt-get", "purge", "-y", *state["packages"])
    attempt("sudo", "rm", "-f", SERVICE, POLICY)
    if os.path.isdir(os.path.dirname(SERVICE)):
        attempt("sudo", "rmdir", "--ignore-fail-on-non-empty", os.path.dirname(SERVICE))
    attempt("sudo", "systemctl", "daemon-reload")
    attempt("sudo", "systemctl", "reload", "dbus")
    attempt("systemctl", "--user", "restart", "wireplumber")
    if problems:
        print("Not everything could be undone. Run it again, or send me this:")
        sys.exit("\n".join(map(mask, problems)))
    os.unlink(STATE)
    print("Everything is back as it was. Turn Bluetooth off and on to reconnect the phone.\n"
          f"The report stays in {REPORT}")


# The calls

class Phone:
    def __init__(self):
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.path = ""
        self.ours = set()  # calls made or answered here

    def ask(self, path, interface, method, args=None):
        """The answer's values. A failure raises RuntimeError."""
        try:
            return self.bus.call_sync(OFONO, path, interface, method, args, None,
                                      self.Gio.DBusCallFlags.NONE, 25000, None).unpack()
        except self.GLib.Error as e:
            raise RuntimeError(e.message) from None

    def find(self):
        """The path of a phone, once it can make calls. Connects to it if needed."""
        for path, properties in self.ask("/", OFONO + ".Manager", "GetModems")[0]:
            if properties.get("Type") != "hfp":
                continue
            self.path = path
            if CALLS in properties.get("Interfaces", ()):
                return path
            for name in ("Powered", "Online"):
                if not properties.get(name):
                    self.ask(path, MODEM, "SetProperty", self.GLib.Variant(
                        "(sv)", (name, self.GLib.Variant("b", True))))
                    break
        return ""

    def calls(self):
        return dict(self.ask(self.path, CALLS, "GetCalls")[0])

    def dial(self, number):
        call = self.ask(self.path, CALLS, "Dial", self.GLib.Variant("(ss)", (number, "")))[0]
        self.ours.add(call)
        return call

    def answer(self, call):
        self.ours.add(call)
        self.ask(call, CALL, "Answer")

    def hang_up(self, call):
        self.ask(call, CALL, "Hangup")


def wait_for(check, seconds, every=0.5):
    """What check() returns once it is true, or None."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(every)
    return None


def voice_streams():
    """Whether the phone's voice links go to and from this laptop's sound devices."""
    try:
        objects = json.loads(run("pw-dump"))
    except (RuntimeError, ValueError):
        return False, "could not read the sound devices"
    nodes = {o["id"]: (o.get("info") or {}).get("props") or {}
             for o in objects if o.get("type", "").endswith(":Node")}
    links = [o.get("info") or {} for o in objects if o.get("type", "").endswith(":Link")]
    voice = {i: p for i, p in nodes.items()
             if p.get("api.bluez5.profile") == "headset-audio-gateway"}
    out = any(n.get("output-node-id") in voice for n in links)
    into = any(n.get("input-node-id") in voice for n in links)
    codecs = {str(p["api.bluez5.codec"]) for p in voice.values() if p.get("api.bluez5.codec")}
    profiles = {str(p.get("api.bluez5.profile")) for p in nodes.values()
                if p.get("api.bluez5.profile")}
    return out and into, (
        f"voice nodes: {len(voice)}, their voice connected: {out}, yours: {into}, "
        f"codec: {', '.join(sorted(codecs)) or '-'}, "
        f"Bluetooth sound: {', '.join(sorted(profiles)) or 'none'}")


def talk(phone, call, what):
    """From an answered call to its end."""
    good, detail = wait_for(lambda: (lambda r: r if r[0] else None)(voice_streams()), 6) \
        or voice_streams()
    report("PASS" if good else "FAIL", f"{what}: sound links ({detail})")
    print("\nTalk for a while. Speak and listen.")
    report("PASS" if yes("Do you hear them clearly?") else "FAIL", f"{what}: you hear them")
    report("PASS" if yes("Do they hear you clearly? (an echo is expected)") else "FAIL",
           f"{what}: they hear you")
    if call in phone.calls():
        phone.hang_up(call)
        gone = wait_for(lambda: call not in phone.calls(), 8)
        report("PASS" if gone else "FAIL", f"{what}: hanging up")
    else:
        report("SKIP", f"{what}: hanging up, as the call had already ended")


def outgoing(phone):
    number = re.sub(r"[ ()-]", "", ask("Number of someone who can talk for a minute "
                                       "(Enter skips this):"))
    if not number:
        return report("SKIP", "calling")
    if not re.fullmatch(r"\+?\d{7,15}", number):
        return report("SKIP", "calling: that is not a full phone number")
    if not yes(f"Call {number} now?"):
        return report("SKIP", "calling")
    call = phone.dial(number)
    report("PASS", "calling: the phone dials")
    print("Ringing. Waiting for them to answer…")

    def answered():
        state = phone.calls().get(call, {}).get("State", "gone")
        return state if state in ("active", "gone", "disconnected") else None
    if wait_for(answered, 60) != "active":
        if call in phone.calls():
            phone.hang_up(call)
        return report("SKIP", "calling: nobody answered")
    talk(phone, call, "calling")


def incoming(phone):
    if not yes("Now the other way: can someone call your phone?"):
        return report("SKIP", "answering")
    print(f"Waiting up to {WAIT} seconds for the call…")
    call = wait_for(lambda: next((path for path, p in phone.calls().items()
                                  if p.get("State") == "incoming"), None), WAIT)
    if not call:
        return report("FAIL", "answering: no call was seen")
    report("PASS", "answering: the call is seen")
    if not yes("It is ringing. Answer it here?"):
        return report("SKIP", "answering: not answered")
    phone.answer(call)
    active = wait_for(lambda: phone.calls().get(call, {}).get("State") == "active", 8)
    report("PASS" if active else "FAIL", "answering: answered from the laptop")
    if active:
        talk(phone, call, "answering")


def try_calls():
    print("""
Before you go on:
  1. Turn Bluetooth off on your other laptop, so that the phone is free.
  2. Pair the phone with this laptop in Settings > Bluetooth, if it is not paired yet.
  3. Turn the laptop's sound up. Do not use Bluetooth headphones for this.""")
    ask("Press Enter when that is done.")
    phone = None
    try:
        phone = Phone()
        phone.ask("/", OFONO + ".Manager", "GetModems")
        report("PASS", "oFono answers")
        print("Looking for the phone…")
        trouble = set()

        def found():
            try:
                return phone.find()
            except RuntimeError as e:  # while the phone is still connecting
                trouble.add(str(e))
        if not wait_for(found, WAIT, 2):
            report("FAIL", "the phone is not ready for calls: " + (
                "seen but not connected" if phone.path else "not seen")
                + "".join(f"; {t}" for t in sorted(trouble)))
            return
        report("PASS", "the phone is ready for calls")
        outgoing(phone)
        incoming(phone)
    except (KeyboardInterrupt, EOFError):
        report("STOP", "you stopped it")
    except (RuntimeError, ImportError) as e:
        report("FAIL", str(e))
    except Exception as e:  # one from the bus itself; still worth a report
        report("FAIL", f"{type(e).__name__}: {e}")
    finally:
        if phone and phone.path:
            try:
                for call in phone.ours & set(phone.calls()):  # never leave one open
                    phone.hang_up(call)
            except RuntimeError:
                pass
        with open(REPORT, "w") as f:
            f.write("\n".join(lines) + "\n")
        print(f"\nThat is the report. Copy the lines with PASS, FAIL or SKIP to the developer, or the "
              f"file\n{REPORT}\n\nTo put the laptop back as it was:\n"
              f"  python3 {os.path.abspath(__file__)} undo")


def main(args):
    if args not in ([], ["call"], ["undo"]):
        sys.exit(__doc__)
    check_computer()
    try:
        if args == ["undo"]:
            return undo()
        if load() is None:
            if args:
                sys.exit("Run it without \"call\" first, to set it up.")
            set_up()
        elif not load()["ready"]:
            sys.exit("Setting up was not finished last time. Put it back first, then start "
                     f"again:\n  python3 {os.path.abspath(__file__)} undo")
    except RuntimeError as e:
        sys.exit(mask(f"\n{e}\n\nTo put back what was changed:\n"
                      f"  python3 {os.path.abspath(__file__)} undo"))
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. If it had begun to change things, put them back with:\n"
                 f"  python3 {os.path.abspath(__file__)} undo")
    try_calls()


if __name__ == "__main__":
    main(sys.argv[1:])
