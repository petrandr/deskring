"""Finding, pairing and connecting the phone over Bluetooth: used by the setup and,
later, from the main window."""
import time

from gi.repository import Adw, GLib, GObject, Gtk

from ..phone.ofono import RESTART
from .radar import Radar

CONNECT_SECONDS = 50


class Panel(Gtk.Box):
    """A column whose content is redrawn for each stage of a connection."""
    __gsignals__ = {"stage-changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                         valign=Gtk.Align.CENTER, margin_top=6, margin_bottom=18,
                         margin_start=18, margin_end=18)
        self._drawn = None

    def draw(self, stage, *parts):
        """Shows the parts, unless this very stage is already on screen."""
        if stage == self._drawn:
            return
        self._drawn = stage
        while child := self.get_first_child():
            self.remove(child)
        for part in parts:
            self.append(part() if callable(part) else part)
        self.emit("stage-changed")

    @staticmethod
    def text(text, *css):
        return Adw.Clamp(maximum_size=400, child=Gtk.Label(
            label=text, wrap="code" not in css, justify=Gtk.Justification.CENTER,
            css_classes=list(css)))

    @staticmethod
    def buttons(*buttons):
        row = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, margin_top=6)
        for label, css, run in buttons:
            button = Gtk.Button(label=label, css_classes=["pill", *css])
            button.connect("clicked", lambda _b, r=run: r())
            row.append(button)
        return row

    @staticmethod
    def finished():
        radar = Radar(size=170)
        radar.finish()
        return radar

    def code(self, name, code, *buttons):
        return (lambda: Radar(size=170), self.text(name, "title-2"),
                self.text("Continue only if the phone shows this same code:"),
                self.text(f"{code[:len(code) // 2]} {code[len(code) // 2:]}", "code"),
                self.buttons(*buttons))

    @staticmethod
    def choices(rows):
        """rows: (title, subtitle, button label, callback)"""
        group = Adw.PreferencesGroup(width_request=340, halign=Gtk.Align.CENTER)
        for title, subtitle, label, run in rows:
            row = Adw.ActionRow(title=title, subtitle=subtitle, use_markup=False)
            row.add_prefix(Gtk.Image(icon_name="phone-symbolic"))
            button = Gtk.Button(label=label, valign=Gtk.Align.CENTER,
                                css_classes=["suggested-action"])
            button.connect("clicked", lambda _b, r=run: r())
            row.add_suffix(button)
            group.add(row)
        return group


class ConnectPanel(Panel):
    def __init__(self, app, another=False):
        """another: to use one instead of the phone that is paired already"""
        super().__init__()
        self.app, self.bluetooth = app, app.bluetooth
        self._for_another = another
        self.error = self._chosen = self._before = ""
        self._target = None   # (address, name) while connecting
        self._deadline = self._timer = 0
        self._handlers = []
        self.connect("map", self._start)
        self.connect("unmap", self._stop)

    @property
    def done(self):
        here = self.app.telephony.gateways.values()
        return self._chosen in here if self.another else bool(here)

    def _start(self, *_):
        self._drawn = None
        self.error = self._chosen = ""  # an error, and the address of the phone to use
        self.another, self._before = self._for_another, self.app.phone_address
        self._handlers = [(self.bluetooth, self.bluetooth.connect("changed", self._show)),
                          (self.bluetooth, self.bluetooth.connect("failed", self._failed)),
                          (self.bluetooth, self.bluetooth.connect("paired", self._paired)),
                          (self.app, self.app.connect("state-changed", self._show))]
        if not self.done:
            self.bluetooth.start()
        self._show()

    def _stop(self, *_):
        for source, handler in self._handlers:
            source.disconnect(handler)
        self._handlers = []
        self._target = None  # the timer ends itself
        self.bluetooth.stop()

    def _failed(self, _bluetooth, text):
        self.error = text
        self._show()

    def _paired(self, _bluetooth, phone):
        self._connect(phone)

    def _pair(self, phone):
        self.error = ""
        self.bluetooth.pair(phone)

    def _pair_again(self, phone):
        self.error = ""
        self.bluetooth.pair_again(phone)

    def _connect(self, phone):
        self.error = ""
        if not self.app.use_phone(phone.address, self._before):
            return
        self._chosen = self._before = phone.address
        self.app.phones.forgotten.discard(phone.address)  # until it says so again
        self._target = (phone.address, phone.name)
        self._deadline = time.monotonic() + CONNECT_SECONDS
        if not self._timer:
            self._timer = GLib.timeout_add_seconds(2, self._tick)
        self.app.phones.refresh()
        self._keep_connecting()
        self._show()

    def _tick(self):
        self._keep_connecting()
        if self._target:
            return GLib.SOURCE_CONTINUE
        self._timer = 0
        return GLib.SOURCE_REMOVE

    def _keep_connecting(self):
        """The phone lists its services a moment after pairing, and may refuse once."""
        if self.done or not self._target:
            self._target = None
        elif self._target[0] in self.app.phones.forgotten:
            self._target = None
            GLib.idle_add(lambda: self._show() and False)
        elif not self.app.telephony.available:
            self._give_up("The computer's Bluetooth calling service is not running")
        elif self.app.restart:
            self._give_up(f"{self._target[1]} is paired. {RESTART}")
        elif time.monotonic() > self._deadline:
            self._give_up(f"{self._target[1]} is paired, but its calls did not connect. In the "
                          "phone's Bluetooth settings, allow phone calls for this computer")
        else:
            for phone in self.app.phones.paired:
                if phone.address == self._target[0]:
                    self.app.phones.connect_phone(phone)

    def _use_another(self):
        self.another, self._chosen, self.error = True, "", ""
        self._show()

    def _give_up(self, text):
        self.error, self._target = text, None
        GLib.idle_add(lambda: self._show() and False)

    def _show(self, *_):
        app, bluetooth, text = self.app, self.bluetooth, self.text
        if self.done:
            self._target = None
            bluetooth.stop()
            address = next(iter(app.telephony.gateways.values()))
            note = ("Loading contacts and recent calls… Allow access if the phone asks."
                    if app.syncing else app.sync_result or "Ready for calls")
            self.draw(("done", address, note), self.finished,
                      text(f"{app.phones.name_for(address)} is connected", "title-2"),
                      text(note, "dim-label"))
        elif self._target:
            self.draw(("connecting", self._target), Radar,
                      text(f"Connecting to {self._target[1]}…", "title-2"),
                      text("Allow contacts, call history and messages if the phone asks", "dim-label"))
        elif bluetooth.pairing:
            name = bluetooth.pairing.name
            if bluetooth.code:
                self.draw(("code", bluetooth.code), *self.code(
                    name, bluetooth.code, ("Cancel", [], lambda: bluetooth.answer(False)),
                    ("Codes match", ["suggested-action"], lambda: bluetooth.answer(True))))
            elif bluetooth.code == "":
                self.draw(("allow", name), lambda: Radar(size=170),
                          text(f"Pair with {name}?", "title-2"),
                          self.buttons(("Cancel", [], lambda: bluetooth.answer(False)),
                                       ("Pair", ["suggested-action"],
                                        lambda: bluetooth.answer(True))))
            else:
                self.draw(("pairing", name), Radar, text(f"Pairing with {name}…", "title-2"),
                          text("Confirm on the phone when it asks", "dim-label"),
                          self.buttons(("Cancel", [], bluetooth.cancel)))
        elif bluetooth.bus and not bluetooth.known:
            self.draw("starting", Radar, text("Starting Bluetooth…", "title-2"))
        elif not bluetooth.adapter:
            self.draw("none", text("No Bluetooth found", "title-2"),
                      text("This computer has no Bluetooth adapter that works",
                           "dim-label"))
        elif not bluetooth.powered:
            self.draw(("off", self.error), lambda: Radar("bluetooth-symbolic", 170),
                      text("Bluetooth is off", "title-2"),
                      *([text(self.error, "error")] if self.error else []),
                      self.buttons(("Turn on Bluetooth", ["suggested-action"],
                                    bluetooth.turn_on)))
        elif bluetooth.again:
            self.draw(("again", bluetooth.again.name), Radar,
                      text(f"Looking for {bluetooth.again.name}…", "title-2"),
                      text("On the phone, keep Settings › Bluetooth open", "dim-label"))
        elif lost := next((p for p in bluetooth.phones
                           if p.paired and p.address in app.phones.forgotten
                           and p.address == (self._chosen if self.another
                                             else app.phone_address)), None):
            self.draw(("lost", lost, self.error), lambda: Radar(size=170),
                      text(f"Pair {lost.name} again", "title-2"),
                      text(self.error, "error") if self.error else
                      text("The phone no longer has this computer in its list. Open "
                           "Settings › Bluetooth on the phone, then continue here.",
                           "dim-label"),
                      self.buttons(("Use another phone", [], self._use_another),
                                   ("Pair again", ["suggested-action"],
                                    lambda: self._pair_again(lost))))
        else:
            phones = [p for p in bluetooth.phones
                      if not self.another or p.address != self._before]
            self.draw(("search", self.error, tuple(phones)),
                      lambda: Radar(size=150 if phones else 220),
                      text("Choose your phone" if phones else "Looking for your phone…",
                           "title-2"),
                      text(self.error, "error") if self.error else
                      text("On the phone, keep Settings › Bluetooth open",
                           "dim-label"),
                      *([self.choices(
                          [(p.name, "Already paired" if p.paired else p.address,
                            "Connect" if p.paired else "Pair",
                            (lambda p=p: self._connect(p)) if p.paired
                            else (lambda p=p: self._pair(p))) for p in phones])]
                        if phones else []))


class PanelDialog(Adw.Dialog):
    def __init__(self, title, panel):
        super().__init__(title=title, content_width=440, content_height=470)
        self.panel = panel
        done = Gtk.Button(label="Done", halign=Gtk.Align.CENTER, margin_bottom=18,
                          css_classes=["pill", "suggested-action"], visible=False)
        done.connect("clicked", lambda *_: self.close())
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(
            child=panel, hscrollbar_policy=Gtk.PolicyType.NEVER))
        view.add_top_bar(Adw.HeaderBar())
        view.add_bottom_bar(done)
        panel.connect("stage-changed", lambda p: done.set_visible(p.done))
        self.set_child(view)
