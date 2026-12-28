"""Hear what others hear on a call, without calling anyone."""
import array
import os
import tempfile
import wave

from gi.repository import Adw, GLib, Gtk

from ..audio import headphones, pipewire
from ..audio.echo import CLEANED
from ..audio.level import (BOOST, FULL, GOOD, LOUD, LOW, NOTHING, Listener, boost_for,
                           decibels, judge, less, lower, loudness)
from ..audio.recording import RATE
from .callwindow import plain_name

SECONDS, STEP_MS = 6, 100
PATIENCE = 30  # steps until the echo canceller is there; without it the test still works
SETTLE = 12    # steps in which it learns the noise of the room
VERDICTS = {
    GOOD: ("Your microphone sounds good", "Play it, to hear what others hear."),
    LOUD: ("Your microphone is too loud", "That distorts your voice and picks up the whole "
           "room, so you sound far away."),
    LOW: ("Your microphone is too quiet", "Sit closer, or turn it up in the system's sound "
          "settings."),
    NOTHING: ("Nothing was heard", "The microphone may be muted, or it is another one that "
              "you speak into.")}


class MicrophoneTest(Adw.Dialog):
    def __init__(self, app, listener=Listener):
        super().__init__(title="Test your microphone", content_width=480, content_height=420)
        self.app, self._listener = app, listener
        self._timer, self._listening, self._path = 0, [], ""
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=28,
                           margin_end=28, margin_bottom=28, valign=Gtk.Align.CENTER)
        view = Adw.ToolbarView(content=self.box)
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        # A call needs the microphone, and the echo canceller, for itself.
        calls = app.connect("state-changed", lambda *_: app.telephony.calls and
                            self.force_close())
        self.connect("closed", lambda *_: (app.disconnect(calls), self._end()))
        self._page("Hear what others hear", "Speak as on a call for a few seconds. Press some "
                   "keys too, if you type during calls. The recording is only kept until you "
                   "close this window.", ("Start", self.start))

    def _page(self, title, text, *buttons):
        while child := self.box.get_first_child():
            self.box.remove(child)
        for label, css in ((title, "title-2"), (text, "dim-label")):
            self.box.append(Gtk.Label(label=label, css_classes=[css], wrap=True,
                                      justify=Gtk.Justification.CENTER, max_width_chars=40))
        row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=10)
        for i, (label, run) in enumerate(buttons):
            button = Gtk.Button(label=label, css_classes=["pill"] + (
                ["suggested-action"] if not i else []))
            button.connect("clicked", lambda _b, run=run: run())
            row.append(button)
        if buttons:
            self.box.append(row)

    def start(self):
        self._end()
        if self.app.telephony.calls:
            return self._page("Not during a call", "Try again after it.")
        objects = pipewire.dump()
        audio = pipewire.read(objects)
        self.name = headphones.call_microphone(
            objects, audio, self.app.config["microphone"], self.app.phone_address)
        if not self.name:
            return self._page("No microphone found", "Connect one and try again.",
                              ("Try again", self.start))
        self.label = "Microphone: " + next(
            plain_name(d) for d in audio.microphones if d.name == self.name)
        self._cleaning = bool(self.app.config["echo-cancel"] and audio.system_speaker and
                              self.app.echo.ensure(self.name, audio.system_speaker,
                                                   pipewire.version() >= (1, 4)))
        self._boost = self.app.config["boost"].get(self.name, 0)
        self._steps, self._raw, self._heard = 0, array.array("h"), array.array("h")
        self._page("Get ready…", self.label)
        self._timer = GLib.timeout_add(STEP_MS, self._wait)

    def _wait(self):
        self._steps += 1
        if self._cleaning and not self._listening:
            node = pipewire.read(pipewire.dump()).echo.get(CLEANED)
            if node is None:
                if self._steps < PATIENCE:
                    return GLib.SOURCE_CONTINUE
                self._cleaning = False
            elif self._boost and not self.app.sound.set_boost(node, self._boost):
                self._boost = 0
        if not self._listening:
            if not self._cleaning:
                self._boost = 0  # it is a part of the echo canceller
            self._steps = 0
            self._listening = [self._listener(name) for name in
                               (self.name, *([CLEANED] if self._cleaning else []))]
        for listener in self._listening:
            listener.read()  # from before the start
        if self._steps < SETTLE:
            return GLib.SOURCE_CONTINUE
        self._steps = 0
        self._page("Speak now", self.label)
        self.bar = Gtk.LevelBar(max_value=60)
        for offset in (Gtk.LEVEL_BAR_OFFSET_LOW, Gtk.LEVEL_BAR_OFFSET_HIGH,
                       Gtk.LEVEL_BAR_OFFSET_FULL):
            self.bar.remove_offset_value(offset)
        self.left = Gtk.Label(css_classes=["title-1", "numeric"], label=str(SECONDS))
        self.box.append(self.bar)
        self.box.append(self.left)
        self._timer = GLib.timeout_add(STEP_MS, self._listen)
        return GLib.SOURCE_REMOVE

    def _listen(self):
        self._steps += 1
        got = [listener.read() for listener in self._listening]
        self._raw.extend(got[0])
        self._heard.extend(got[-1])
        if len(got[-1]) >= RATE // 10:
            self.bar.set_value(max(0, 60 + loudness(got[-1])))
        left = SECONDS - self._steps * STEP_MS // 1000
        self.left.set_label(str(left))
        if left > 0:
            return GLib.SOURCE_CONTINUE
        self._timer = 0
        self._stop_listening()
        self._show()
        return GLib.SOURCE_REMOVE

    def _show(self):
        verdict = self.verdict = judge(self._raw, self._heard, self._boost)
        title, text = VERDICTS[verdict]
        percent = self._volume()[1]
        if percent is not None:
            text += f" It is at {percent}%" + (", with a boost." if self._boost else ".")
        buttons = [("Play", self.play), ("Test again", self.start)]
        more = verdict == LOW and self._cleaning and (percent or 0) >= FULL and min(
            BOOST, self._boost + boost_for(loudness(self._heard), decibels(
                max(map(abs, self._heard)))))
        if more and more > self._boost:
            text = ("Even at its highest volume. Deskring can boost it on calls. Other apps are "
                    "not affected.")
            buttons.insert(0, ("Boost it", lambda: self._set_boost(more)))
        elif verdict == LOUD and self._boost:
            buttons.insert(0, ("Lower the boost", lambda: self._set_boost(less(self._boost))))
        elif verdict == GOOD and self._boost:
            buttons.append(("Remove boost", lambda: self._set_boost(0)))
        elif verdict == LOUD and percent:
            buttons.insert(0, (f"Lower it to {lower(percent)}%", self._lower))
        elif verdict == NOTHING:
            buttons.pop(0)
        if verdict != NOTHING:
            self._save()
        self._page(title, text, *buttons)

    def _volume(self):
        """(id, percent) of the microphone."""
        return next(((o["id"], pipewire.volume(o["info"])[0]) for o in pipewire.dump()
                     if ((o.get("info") or {}).get("props") or {}).get("node.name")
                     == self.name), (None, None))

    def _lower(self):
        node, percent = self._volume()
        if percent and self.app.sound.set_volume(node, lower(percent)):
            self._page(f"Lowered to {lower(percent)}%", "Other apps use this volume too. Test "
                       "it once more, to hear the difference.", ("Test again", self.start))
        else:
            self._page("Could not lower it", "Try the system's sound settings.",
                       ("Test again", self.start))

    def _set_boost(self, decibels):
        self.app.set_boost(self.name, decibels)
        self._page("Boosted on calls" if decibels else "The boost is off", "Test it once more, to "
                   "hear the difference.", ("Test again", self.start))

    def _save(self):
        folder = os.path.join(GLib.get_user_runtime_dir(), "deskring")  # in memory
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            handle, self._path = tempfile.mkstemp(".wav", "test-", folder)
            with os.fdopen(handle, "wb") as f, wave.open(f, "wb") as sound:
                sound.setparams((1, 2, RATE, 0, "NONE", ""))
                sound.writeframes(self._heard.tobytes())
        except OSError:
            pass  # Play does nothing then

    def play(self):
        self.app.sound.play(self._path)

    def _stop_listening(self):
        for listener in self._listening:
            listener.stop()
        self._listening = []
        if not self.app.telephony.calls:
            self.app.echo.stop()

    def _end(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self._stop_listening()
        self.app.sound.stop_playing()
        if self._path:
            try:
                os.unlink(self._path)
            except OSError:
                pass
            self._path = ""
