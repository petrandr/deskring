"""The small window shown while the phone is ringing or in a call."""
from gi.repository import Adw, GLib, Gtk

from ..phone.tracker import OUTGOING
from .pictures import picture

STATES = {"incoming": "Incoming call", "waiting": "Another call is waiting",
          "dialing": "Calling…", "alerting": "Ringing…", "held": "On hold"}
KEYS = (("1", ""), ("2", "ABC"), ("3", "DEF"), ("4", "GHI"), ("5", "JKL"), ("6", "MNO"),
        ("7", "PQRS"), ("8", "TUV"), ("9", "WXYZ"), ("*", ""), ("0", "+"), ("#", ""))


def keypad(on_key, spacing=12):
    grid = Gtk.Grid(row_spacing=spacing - 2, column_spacing=spacing + 6,
                    halign=Gtk.Align.CENTER)
    for i, (key, letters) in enumerate(KEYS):
        face = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        face.append(Gtk.Label(label=key, css_classes=["digit"]))
        if letters:
            face.append(Gtk.Label(label=letters, css_classes=["letters"]))
        button = Gtk.Button(child=face, css_classes=["key"])
        button.update_property([Gtk.AccessibleProperty.LABEL], [key])
        button.connect("clicked", lambda _b, k=key: on_key(k))
        grid.attach(button, i % 3, i // 3, 1, 1)
    return grid


def control(icon, label, on_click, css=("control",), toggled=None):
    """A round button with its name below. toggled: its state, if it has one."""
    kind = Gtk.Button if toggled is None else Gtk.ToggleButton
    button = kind(icon_name=icon, halign=Gtk.Align.CENTER, css_classes=list(css))
    button.update_property([Gtk.AccessibleProperty.LABEL], [label])
    if toggled:
        button.set_active(True)
    button.connect("clicked", lambda *_: on_click())
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, width_request=84)
    box.append(button)
    box.append(Gtk.Label(label=label, css_classes=["caption"]))
    return box


def plain_name(device):
    """Not every phone user knows what "Built-in Audio" is."""
    return "This computer" if device.label == "Built-in Audio" else device.label


class DevicePicker(Gtk.MenuButton):
    """Chooses a speaker or microphone. The first entry leaves it to the system."""
    def __init__(self, app, kind, icon):
        super().__init__(css_classes=["device"], direction=Gtk.ArrowType.UP,
                         tooltip_text=kind.capitalize())
        self.app, self.kind = app, kind
        self._state = None
        face = Gtk.Box(spacing=8)
        face.append(Gtk.Image(icon_name=icon))
        self.name = Gtk.Label(label="This computer", ellipsize=3, max_width_chars=13)
        face.append(self.name)
        self.set_child(face)
        self.options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_popover(Gtk.Popover(child=self.options, css_classes=["menu"]))

    def show_devices(self, devices, used, away=False):
        """used: the name of the one that is used now. away: the phone has the sound."""
        names = [d.name for d in devices]
        wanted = self.app.config[self.kind]
        wanted = wanted if wanted in names else ""
        if (devices, wanted, used, away) == self._state:
            return
        self._state = (devices, wanted, used, away)
        using = next((plain_name(d) for d in devices if d.name == (wanted or used)), "")
        self.name.set_label("Your phone" if away else using or "This computer")
        self.set_tooltip_text(f"{self.kind.capitalize()}: {self.name.get_label()}")
        while child := self.options.get_first_child():
            self.options.remove(child)
        self.options.append(Gtk.Label(label=self.kind.capitalize(), xalign=0, margin_start=12,
                                      margin_top=6, margin_bottom=6, css_classes=["heading"]))
        system = next((plain_name(d) for d in devices if d.name == used), "")
        for name, label, note in [("", "As in the sound settings", "" if wanted else system)] + [
                (d.name, plain_name(d), "" if not d.bluetooth else
                 "If the call breaks up, choose another" if self.kind == "speaker" else
                 "Needs another Bluetooth chip than the phone's") for d in devices]:
            row = Gtk.Box(spacing=12)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            text.append(Gtk.Label(label=label, xalign=0))
            if note:
                text.append(Gtk.Label(label=note, xalign=0,
                                      css_classes=["caption", "dim-label"]))
            row.append(text)
            row.append(Gtk.Image(icon_name="object-select-symbolic",
                                 opacity=1 if name == wanted else 0))
            button = Gtk.Button(child=row, css_classes=["flat"])
            button.connect("clicked", lambda _b, n=name: self._choose(n))
            self.options.append(button)

    def _choose(self, name):
        self.popdown()
        self.app.choose_device(self.kind, name)
        if self._state:
            devices, _wanted, used, away = self._state
            self.show_devices(devices, used, away)


class CallWindow(Adw.Window):
    def __init__(self, app):
        super().__init__(application=app, title="Phone call", default_width=360,
                         resizable=False, hide_on_close=True)
        self.add_css_class("call-window")
        self.app = app
        self._photos = []
        self._shown = None  # each call and its name, to rebuild only on change
        self._timers = []
        self._keys_open = False
        self.replies = None  # the button for declining with a message
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20,
                           margin_start=24, margin_end=24, vexpand=True)
        self.speaker = DevicePicker(app, "speaker", "audio-volume-high-symbolic")
        self.microphone = DevicePicker(app, "microphone", "audio-input-microphone-symbolic")
        devices = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, margin_top=26, margin_bottom=22,
                          margin_start=16, margin_end=16)
        devices.append(self.speaker)
        devices.append(self.microphone)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(self.box)
        content.append(devices)
        self.warning = Gtk.Box(spacing=12, visible=False, css_classes=["other-call"],
                               margin_start=16, margin_end=16, margin_bottom=18)
        self.warning_text = Gtk.Label(xalign=0, wrap=True, hexpand=True, max_width_chars=24,
                                      css_classes=["caption"])
        self.warning.append(self.warning_text)
        self.help = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=["record"])
        self.help.connect("clicked", lambda *_: self._help())
        self.warning.append(self.help)
        self._help = lambda: None
        content.append(self.warning)
        view = Adw.ToolbarView(content=content)
        self.record = Gtk.Button(css_classes=["record"], visible=False)
        self.record.connect("clicked", lambda *_: self._toggle_recording())
        face = Gtk.Box(spacing=8)
        face.append(Gtk.Box(css_classes=["record-dot"], valign=Gtk.Align.CENTER))
        self.record_text = Gtk.Label(css_classes=["numeric"])
        face.append(self.record_text)
        self.record.set_child(face)
        header = Adw.HeaderBar(show_title=False)
        header.pack_start(self.record)
        view.add_top_bar(header)
        self.set_content(view)
        GLib.timeout_add_seconds(1, self._tick)

    def show_devices(self, audio, away=False):
        self.speaker.show_devices(audio.speakers, audio.speaker_name or audio.system_speaker,
                                  away)
        self.microphone.show_devices(
            audio.microphones, audio.microphone_name or audio.system_microphone, away)
        # Moving to another microphone would briefly let a muted voice through.
        self.microphone.set_sensitive(not self.app.sound.muted)

    def show_warning(self, text, button="", run=lambda: None):
        """About the sound of the call. button: what can be done about it, by run."""
        self._help = run
        self.help.set_label(button)
        self.help.set_visible(bool(button))
        self.warning_text.set_label(text)
        self.warning.set_visible(bool(text))

    def show_calls(self, calls):
        # The ringing call first: it is the one that needs a decision.
        calls = sorted(calls, key=lambda c: (not c.ringing, c.state == "held"))
        shown = [(c, self.app.display_name(c)) for c in calls]
        photos = [picture(self.app.book, name, c.number) for c, name in shown]
        if shown == self._shown and photos == self._photos:
            return
        self._shown, self._photos = shown, photos
        self._draw()
        self.show_recording()
        if not calls:
            self._keys_open = False
            self.warning.set_visible(False)
            self.set_visible(False)

    def _toggle_recording(self):
        if self.app.recorded:
            return self.app.stop_recording()
        call = self._active_call()
        if call:
            self.app.start_recording(call)

    def _active_call(self):
        return next((c for c, _n in self._shown or () if c.state == "active"), None)

    def show_recording(self):
        on = bool(self.app.recorded)
        paused = on and self.app.recorder.paused
        self.record.set_visible(
            on or self.app.config["recording"] and bool(self._active_call()))
        self.record.set_css_classes(
            ["record", *(["on"] if on else []), *(["paused"] if paused else [])])
        self.record.set_tooltip_text("Stop recording" if on else "Record this call")
        minutes, seconds = divmod(self.app.recorder.seconds, 60)
        self.record_text.set_label("Recording paused" if paused else
                                   f"Recording {minutes:02}:{seconds:02}" if on else "Record")

    def redraw(self):
        if self._shown:
            self._draw()

    def _draw(self):
        self._timers, self.replies = [], None
        while child := self.box.get_first_child():
            self.box.remove(child)
        for i, (call, name) in enumerate(self._shown):
            self.box.append(self._other_call(call, name) if i else self._main_call(call, name))
        self._tick()

    def _status(self, call, *css):
        label = Gtk.Label(css_classes=["numeric", *css])
        self._timers.append((label, call))
        return label

    def _main_call(self, call, name):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        keys = self._keys_open and call.state == "active"
        if not keys:
            halo = Gtk.Box(halign=Gtk.Align.CENTER, margin_top=14, margin_bottom=20,
                           css_classes=["halo", *(["ringing"] if call.ringing else [])])
            halo.append(Adw.Avatar(size=112, text=name, show_initials=name != call.number,
                                   custom_image=picture(self.app.book, name, call.number)))
            box.append(halo)
        box.append(Gtk.Label(label=name, wrap=True, justify=Gtk.Justification.CENTER, lines=2,
                             ellipsize=3, css_classes=["name"]))
        if call.number and name != call.number and not keys:
            box.append(Gtk.Label(label=call.number, selectable=True, can_focus=False,
                                 css_classes=["soft", "numeric"]))
        box.append(self._status(call, "status", "soft"))
        if keys:
            pad = keypad(lambda key: self.app.telephony.send_tone(call, key))
            pad.set_margin_top(12)
            box.append(pad)
        for row in self._controls(call):
            row.set_halign(Gtk.Align.CENTER)
            row.set_margin_top(22 if row.get_css_name() == "box" else 8)
            box.append(row)
        return box

    def _controls(self, call):
        app = self.app
        row = Gtk.Box(spacing=12)
        if call.ringing:
            row.set_spacing(56)
            row.append(control("call-stop-symbolic", "Reject", lambda: app.reject(call),
                               ("hang-up", "big")))
            row.append(control(
                "call-start-symbolic",
                "Hold and answer" if call.state == "waiting" else "Answer",
                lambda: app.telephony.answer(call), ("answer", "big")))
            rows = [row]
            if app.can_decline_with_message(call):
                rows.append(self._replies(call))
            if call.state != "incoming":
                return rows
            if app.is_silent:
                quiet = Gtk.Box(spacing=8, css_classes=["soft"])
                quiet.append(Gtk.Image(icon_name="audio-volume-muted-symbolic"))
                quiet.append(Gtk.Label(label="Silent"))
                return [*rows, quiet]
            silence = Gtk.Button(label="Silence ringing", css_classes=["flat", "soft"])
            silence.connect("clicked", lambda *_: app.sound.stop())
            silence.set_margin_top(0)
            return [*rows, silence]
        if call.state == "active":
            row.append(self._mute())

            def toggle_keys():
                self._keys_open = not self._keys_open
                self._draw()
            row.append(control("input-dialpad-symbolic", "Keypad", toggle_keys,
                               toggled=self._keys_open))
        if self._may_swap(call):
            row.append(self._hold(call))
        end = control("call-stop-symbolic", "Hang up", lambda: app.telephony.hang_up(call),
                      ("hang-up", "big"))
        return [row, end] if row.get_first_child() else [end]

    def _replies(self, call):
        options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        popover = Gtk.Popover(child=options, css_classes=["menu"])
        options.append(Gtk.Label(label="Decline and send", xalign=0, margin_start=12,
                                 margin_top=6, margin_bottom=6, css_classes=["heading"]))

        def add(text, run):
            button = Gtk.Button(css_classes=["flat"], child=Gtk.Label(
                label=text, xalign=0, wrap=True, max_width_chars=34))

            def clicked(_button):
                popover.popdown()
                run()
            button.connect("clicked", clicked)
            options.append(button)
        for text in filter(None, self.app.config["replies"]):
            add(text, lambda t=text: self.app.decline_with(call, t))
        if not self.app.locked:
            options.append(Gtk.Separator(margin_top=4, margin_bottom=4))
            add("Write a message…", lambda: self.app.decline_and_write(call))
        self.replies = Gtk.MenuButton(popover=popover, direction=Gtk.ArrowType.UP, child=(
            Adw.ButtonContent(icon_name="mail-unread-symbolic", label="Decline with a message")),
            css_classes=["device"])
        self.replies.path = call.path
        return self.replies

    def choose_reply(self, call):
        """Opens the list, once the window is there."""
        def popup():
            if self.replies and self.replies.path == call.path and self.replies.get_mapped():
                self.replies.popup()
            return GLib.SOURCE_REMOVE
        GLib.timeout_add(150, popup)

    def _may_swap(self, call):
        # With a call waiting, the phone's swap command would answer that one.
        return call.state not in OUTGOING and not any(
            c.state == "waiting" for c, _n in self._shown)

    def _hold(self, call):
        held = call.state == "held"
        return control(f"media-playback-{'start' if held else 'pause'}-symbolic",
                       "Resume" if held else "Hold", lambda: self.app.telephony.swap(call))

    def _mute(self):
        muted = self.app.sound.muted

        def toggle():
            if not self.app.sound.set_muted(not muted):
                self.app.tell("Could not change the microphone: the other person "
                              "may still hear you")
            self.microphone.set_sensitive(not self.app.sound.muted)
            self._draw()
        return control(f"microphone-{'disabled' if muted else 'sensitivity-high'}-symbolic",
                       "Unmute" if muted else "Mute", toggle, toggled=muted)

    def _other_call(self, call, name):
        app = self.app
        box = Gtk.Box(spacing=12, css_classes=["other-call"])
        box.append(Adw.Avatar(size=40, text=name, show_initials=name != call.number,
                              custom_image=picture(self.app.book, name, call.number)))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                       valign=Gtk.Align.CENTER)
        text.append(Gtk.Label(label=name, xalign=0, ellipsize=3, css_classes=["heading"]))
        status = self._status(call, "caption", "soft")
        status.set_xalign(0)
        text.append(status)
        box.append(text)

        def small(icon, label, run, css):
            button = Gtk.Button(icon_name=icon, tooltip_text=label, valign=Gtk.Align.CENTER,
                                css_classes=[css])
            button.connect("clicked", lambda *_: run())
            box.append(button)
        # Beside an active call the phone's swap already happens from the main one.
        if call.state == "held" and self._may_swap(call):
            small("media-playback-start-symbolic", "Resume", lambda: app.telephony.swap(call),
                  "control")
        small("call-stop-symbolic", "Hang up", lambda: app.telephony.hang_up(call), "hang-up")
        return box

    def _tick(self):
        if self.app.recorded:
            self.show_recording()
        for label, call in self._timers:
            seconds = self.app.tracker.duration(call.path)
            if call.state == "active" and seconds is not None:
                hours, rest = divmod(seconds, 3600)
                clock = f"{rest // 60:02}:{rest % 60:02}"
                label.set_label(f"{hours}:{clock}" if hours else clock)
            else:
                label.set_label(STATES.get(call.state, ""))
        return GLib.SOURCE_CONTINUE
