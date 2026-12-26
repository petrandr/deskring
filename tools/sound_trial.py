#!/usr/bin/env python3
"""Deskring's own call and sound code in one real call on Ubuntu 24.04.

    python3 tools/sound_trial.py

Run ofono_trial.py first and leave its setup in place. This needs the whole project folder.
The report has no names, numbers or addresses; it is shown and saved as
~/deskring-sound-report.txt. The recording it makes is deleted at the end."""
import os
import re
import shutil
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import ofono_trial as trial  # noqa: E402
from ofono_trial import report  # noqa: E402

REPORT = os.path.join(trial.HOME, "deskring-sound-report.txt")


def check(good, text):
    report("PASS" if good else "FAIL", text)
    return good


class Test:
    def __init__(self):
        from gi.repository import Gio, GLib
        from deskring.audio import pipewire
        from deskring.audio.echo import EchoCanceller
        from deskring.phone.ofono import OFono, phone_service
        from deskring.phone.phones import Phones
        from deskring.audio.recording import Recorder
        from deskring.audio.sound import Sound
        self.pipewire, self.context = pipewire, GLib.MainContext.default()
        self.config_dir = GLib.get_user_config_dir()
        system = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.errors = []
        self.phones = Phones(system)
        self.phone = phone_service(Gio.bus_get_sync(Gio.BusType.SESSION), system)
        check(isinstance(self.phone, OFono), "Deskring chooses oFono here "
              f"(PipeWire {'.'.join(map(str, pipewire.version()))})")
        self.phone.connect("failed", lambda _t, text: self.errors.append(text))
        self.echo, self.sound, self.recorder = EchoCanceller(), Sound(), Recorder()
        self.quiet = []
        self.recorder.connect("quiet", lambda _r, side: self.quiet.append(side))
        self.recorder.connect("failed", lambda _r, text: self.errors.append(text))
        self.routed, self.audio = {}, pipewire.Audio()
        self.speaker = self.folder = self.rule = ""

    # Waiting, while Deskring's code goes on working

    def until(self, condition, seconds, follow=False):
        end, next_look = time.monotonic() + seconds, 0
        while True:
            while self.context.iteration(False):
                pass
            if follow and time.monotonic() >= next_look:
                self.follow()
                next_look = time.monotonic() + 1
            if condition():
                return True
            if time.monotonic() > end:
                return False
            time.sleep(0.02)

    def ask(self, question, text, follow=True):
        answers = []

        def read():
            try:
                answers.append(question(text))
            except (EOFError, KeyboardInterrupt):
                answers.append(None)
        threading.Thread(target=read, daemon=True).start()
        self.until(lambda: answers, 600, follow)
        if not answers or answers[0] is None:
            raise KeyboardInterrupt
        return answers[0]

    def yes(self, text):
        return self.ask(trial.yes, text)

    # What App._follow_audio does once a second

    def follow(self):
        from deskring.audio.echo import CLEANED, MICROPHONE, SPEAKER
        from deskring.audio.recording import node_name
        objects = self.pipewire.dump()
        audio = self.audio = self.pipewire.read(objects)
        microphone = audio.default_microphone
        targets = [(stream, self.speaker) for stream in audio.voice_out]
        if audio.voice_in and audio.speaker_name:
            if CLEANED not in audio.echo:
                self.echo.ensure(microphone, audio.speaker_name)
            else:
                targets += [(audio.echo.get(MICROPHONE), microphone),
                            (audio.echo.get(SPEAKER), audio.speaker_name)]
                microphone = CLEANED
        targets += [(stream, microphone) for stream in audio.voice_in]
        for stream, device in targets:
            if stream and self.routed.get(stream, "") != device:
                if self.pipewire.route(stream, device):
                    self.routed[stream] = device
        if self.recorder.recording:
            self.pipewire.change_links(*self.pipewire.recording_links(
                objects, node_name("voice"), node_name("microphone")))
        self.sound.keep_muted(audio.microphones_in_use)

    def cleaned(self):
        """Whether the call takes its microphone from the echo canceller."""
        from deskring.audio.echo import CLEANED
        objects = self.pipewire.dump()
        audio = self.pipewire.read(objects)
        return any(o.get("type", "").endswith(":Link")
                   and o["info"].get("output-node-id") == audio.echo.get(CLEANED, -1)
                   and o["info"].get("input-node-id") in audio.voice_in for o in objects)

    # The steps

    def microphone_rule(self):
        self.rule = self.pipewire.set_up_microphone(self.config_dir)
        if not self.rule:
            return report("SKIP", "microphone rule: there already, or no built-in microphone")
        trial.restart_sound()
        check(self.until(lambda: self.pipewire.read(self.pipewire.dump()).speakers, 15),
              "sound service works with the microphone rule")

    def connect(self):
        self.until(lambda: self.phones.paired, 10)
        if not check(self.phones.paired, "a paired phone is found"):
            return False
        for _ in range(3):  # as Deskring does, again and again
            for phone in self.phones.paired:
                self.phones.connect_phone(phone, self.errors.append)
            if self.until(lambda: self.phone.gateways, 25):
                break
        return check(self.phone.gateways, "Deskring's way of connecting makes oFono ready"
                     + "".join(f"; {e}" for e in self.errors))

    def state(self):
        return self.phone.calls[0].state if self.phone.calls else ""

    def call(self):
        number = re.sub(r"[ ()-]", "", self.ask(trial.ask, "Number to call:", False))
        if not re.fullmatch(r"\+?\d{7,15}", number) or not self.ask(
                trial.yes, f"Call {number} now?", False):
            report("SKIP", "the call")
            return False
        self.phone.dial(number)
        print("Ringing. Waiting for them to answer…")
        self.until(lambda: self.phone.calls or self.errors, 15)
        self.until(lambda: self.state() in ("active", ""), 60)
        return check(self.state() == "active", "the call is answered")

    def talk(self):
        self.until(self.cleaned, 15, follow=True)
        audio = self.audio
        check(audio.voice_in and audio.voice_out, "the call's sound streams are found")
        if self.rule:
            check(audio.default_microphone == self.rule, "the microphone rule is applied")
        check(self.cleaned(), "echo removal is running and used by the call")
        print("\nAsk them to say something, and to listen for their own voice coming back.")
        check(self.yes("Do you hear each other clearly?"), "voices are clear")
        check(self.yes("Do they hear NO echo of themselves?"), "no echo")

        muted = self.sound.set_muted(True)
        check(muted, "mute works on the microphone")
        if muted:
            print("\nYou are muted now. Say something.")
            check(self.yes("Is it true that they did NOT hear you?"), "muted: not heard")
        self.sound.set_muted(False)
        check(self.yes("You are no longer muted. Do they hear you again?"), "unmuted: heard")

        others = [d for d in self.audio.speakers if d.name != self.audio.speaker_name]
        if others:
            before, self.speaker = self.audio.speaker_name, others[0].name
            check(self.until(lambda: self.audio.speaker_name == self.speaker, 8, True),
                  "the call moves to another speaker")
            self.speaker = before
            check(self.until(lambda: self.audio.speaker_name == before, 8, True),
                  "and back")
        else:
            report("SKIP", "another speaker: there is only one")
        self.record()

        self.phone.swap(self.phone.calls[0])
        held = check(self.until(lambda: self.state() == "held", 8), "hold")
        if held:
            self.phone.swap(self.phone.calls[0])
            check(self.until(lambda: self.state() == "active", 8), "resume")

    def record(self):
        if not self.yes("Next, 10 seconds are recorded to test that. Do they agree?"):
            return report("SKIP", "recording")
        self.folder = tempfile.mkdtemp(prefix="deskring-")
        path = os.path.join(self.folder, "call.ogg")
        try:
            self.recorder.start(path)
        except Exception as e:  # GStreamer or one of its parts may be missing
            return report("FAIL", f"recording starts: {type(e).__name__}: {e}")
        print("Recording. Both say something for 10 seconds…")
        self.until(lambda: not self.recorder.recording, 10, follow=True)
        check(self.recorder.recording, "recording keeps running")
        self.recorder.stop()
        check(not self.quiet, "both sides are captured" + (
            f"; nothing from: {', '.join(self.quiet)}" if self.quiet else ""))
        # Silence makes a file too: whether the voices are in it is heard at the end.
        check(os.path.getsize(path) > 1000, "a recording file is written")

    def end(self):
        if self.phone.calls:
            self.phone.hang_up(self.phone.calls[0])
            check(self.until(lambda: not self.phone.calls, 10), "hanging up")
        self.echo.stop()
        path = os.path.join(self.folder, "call.ogg")
        if self.folder and os.path.exists(path) and os.path.getsize(path):
            self.ask(trial.ask, "Press Enter to hear the recording.", False)
            try:
                trial.run("gst-launch-1.0", "-q", "playbin", f"uri=file://{path}")
            except (OSError, RuntimeError):
                try:
                    trial.run("pw-play", path)
                except (OSError, RuntimeError) as e:
                    return report("FAIL", f"playing the recording: {e}")
            check(self.ask(trial.yes, "Did you hear both voices?", False), "recording has both")

    def clean_up(self):
        """Also after a crash, or when stopped."""
        self.sound.set_muted(False)
        self.recorder.stop()
        self.echo.stop()
        for call in list(self.phone.calls):
            self.phone.hang_up(call)
        self.until(lambda: not self.phone.calls, 8)
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
        if self.rule:
            os.unlink(os.path.join(self.config_dir,
                                   "wireplumber/bluetooth.lua.d/51-deskring.lua"))
            trial.restart_sound()


def main():
    trial.check_computer()
    state = trial.load()
    if not state or not state["ready"]:
        sys.exit("Run ofono_trial.py first, and do not undo it before this test.")
    print("""This makes one call of about three minutes. Before you go on:
  1. Close Deskring and turn Bluetooth off on your other laptop.
  2. Use this laptop's speakers and turn them up. No headphones: the test is about echo.
  3. Have someone ready who can talk, and tell them what they hear.""")
    test = None
    try:
        trial.ask("Press Enter when that is done.")
        test = Test()
        test.microphone_rule()
        if test.connect() and test.call():
            test.talk()
        test.end()
    except (KeyboardInterrupt, EOFError):
        report("STOP", "you stopped it")
    except Exception as e:  # still worth a report
        report("FAIL", f"{type(e).__name__}: {e}")
    finally:
        if test:
            for text in test.errors:
                report("NOTE", text)
            try:
                test.clean_up()
            except Exception as e:
                report("FAIL", f"cleaning up: {type(e).__name__}: {e}")
        with open(REPORT, "w") as f:
            f.write("\n".join(trial.lines) + "\n")
        print(f"\nThat is the report. It is also in {REPORT}\nPlease send it to the developer.")


if __name__ == "__main__":
    main()
