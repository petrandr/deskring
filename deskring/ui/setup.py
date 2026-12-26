"""The guided setup shown until Deskring has been set up once."""
from gi.repository import Adw, GLib, Gtk

from .compat import wrap_box
from .connect import ConnectPanel
from ..edition import DEV, NAME
from .notifications import PairPanel
from ..passcode import MIN_LENGTH
from .radar import Radar

APPEARANCES = (("light", "Light"), ("dark", "Dark"), ("system", "Same as system"))


def first_name():
    name = GLib.get_real_name()
    return "" if name == "Unknown" else name.split(" ")[0]


class SetupPage(Adw.Bin):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.stack = Gtk.Stack(hhomogeneous=False,
                               transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
                               transition_duration=280, vexpand=True)
        self.phone = ConnectPanel(app)
        self.notifications = PairPanel(app)
        self.steps = [
            ("look", f"Welcome to {NAME}", "How should it look?", self._look()),
            ("name", "What should we call you?", "Only used to greet you on this computer",
             self._name()),
            ("phone", "Connect your phone", "For calls, contacts and recent calls",
             self.phone),
            ("notifications", "Phone notifications", "Optional. Uses the free KDE Connect app",
             self.notifications),
            ("protect", "Make it yours", "You can change all of this later in Preferences",
             self._protect()),
            ("ready", "", "", self._ready())]
        for name, title, subtitle, content in self.steps:
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                           valign=Gtk.Align.CENTER, margin_start=24, margin_end=24)
            if title:
                page.append(Gtk.Label(label=title, wrap=True, justify=Gtk.Justification.CENTER,
                                      css_classes=["setup-title"]))
                page.append(Gtk.Label(label=subtitle, wrap=True, margin_bottom=16,
                                      justify=Gtk.Justification.CENTER,
                                      css_classes=["dim-label"]))
            page.append(content)
            self.stack.add_named(Gtk.ScrolledWindow(
                child=page, hscrollbar_policy=Gtk.PolicyType.NEVER), name)

        self.dots = [Gtk.Box(css_classes=["step"], valign=Gtk.Align.CENTER)
                     for _ in self.steps]
        self.progress = dots = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        for dot in self.dots:
            dots.append(dot)
        self.back = Gtk.Button(label="Back", css_classes=["pill", "flat"])
        self.back.connect("clicked", lambda *_: self.go(self.step - 1))
        self.next = Gtk.Button(css_classes=["pill", "suggested-action"])
        self.next.connect("clicked", self._next)
        bar = Gtk.CenterBox(start_widget=self.back, center_widget=dots, end_widget=self.next,
                            margin_top=12, margin_bottom=20, margin_start=12, margin_end=12)
        view = Adw.ToolbarView(content=self.stack, css_classes=["setup"])
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        view.add_bottom_bar(bar)
        self.set_child(view)
        for panel in (self.phone, self.notifications):
            panel.connect("stage-changed", lambda *_: self._update())
        self.restart()

    def restart(self):
        self.name.set_text(self.app.config["name"] or first_name())
        self.looks[self.app.config["appearance"]].set_active(True)
        for row in (self.passcode, self.again):
            row.set_text("")
        self.autostart.set_active(self.app.autostart)
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.go(0)
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)

    def go(self, step):
        self.step = step
        name = self.steps[step][0]
        self.stack.set_visible_child_name(name)
        for i, dot in enumerate(self.dots):
            dot.set_css_classes(["step", *(["now"] if i == step else
                                           ["past"] if i < step else [])])
        if name == "ready":
            who = self.app.config["name"]
            self.ready_title.set_label(f"You're all set, {who}" if who else "You're all set")
            self.ready_text.set_label(
                "Calls to your phone will ring here too." if self.phone.done else
                "You can connect your phone at any time from the main window.")
        self._update()
        if name == "name":
            self.name.grab_focus()

    def _update(self):
        name = self.steps[self.step][0]
        panel = {"phone": self.phone, "notifications": self.notifications}.get(name)
        skip = bool(panel and not panel.done)
        self.next.set_label("Skip for now" if skip else
                            f"Open {NAME}" if name == "ready" else "Continue")
        self.next.set_css_classes(["pill", "flat" if skip else "suggested-action"])
        self.back.set_opacity(1 if self.step else 0)
        self.back.set_sensitive(self.step > 0)

    def _next(self, *_):
        name = self.steps[self.step][0]
        if name == "name":
            self.app.set_option("name", self.name.get_text().strip()[:40])
        elif name == "protect" and not self._save_protection():
            return
        elif name == "ready":
            return self.app.finish_setup()
        self.go(self.step + 1)

    # Steps

    def _look(self):
        row = wrap_box(child_spacing=18, line_spacing=12, align=0.5)
        self.looks, first = {}, None
        for key, label in APPEARANCES:
            screen = Gtk.Box(css_classes=["preview", key], overflow=Gtk.Overflow.HIDDEN)
            for half in (("light", "dark") if key == "system" else (key,)):
                part = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True,
                               css_classes=["screen", half])
                for css in ("bar", "line", "line short"):
                    part.append(Gtk.Box(css_classes=css.split(), halign=Gtk.Align.START))
                screen.append(part)
            face = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            face.append(screen)
            face.append(Gtk.Label(label=label))
            button = Gtk.ToggleButton(child=face, css_classes=["look"], group=first,
                                      hexpand=False)
            button.connect("toggled", lambda b, k=key: b.get_active()
                           and k != self.app.config["appearance"]
                           and self.app.set_option("appearance", k))
            first = first or button
            self.looks[key] = button
            row.append(button)
        return row

    def _name(self):
        self.name = Gtk.Entry(placeholder_text="Your name", xalign=0.5, max_length=40,
                              width_request=300, halign=Gtk.Align.CENTER,
                              css_classes=["passcode"])
        self.name.connect("activate", self._next)
        return self.name

    def _protect(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        lock = Adw.PreferencesGroup(
            title="Passcode", description="Optional. Hides your calls, contacts and "
            "notifications when you are away. Incoming calls can always be answered.")
        self.passcode = Adw.PasswordEntryRow(title="Passcode")
        self.again = Adw.PasswordEntryRow(title="Passcode again")
        for row in (self.passcode, self.again):
            row.connect("changed", lambda *_: self.problem.set_visible(False))
            row.connect("entry-activated", self._next)
            lock.add(row)
        self.problem = Gtk.Label(css_classes=["error"], visible=False)
        start = Adw.PreferencesGroup()
        self.autostart = Adw.SwitchRow(title="Start at login",
                                       subtitle="So that you never miss a call",
                                       visible=not DEV)
        start.add(self.autostart)
        for child in (lock, self.problem, start):
            box.append(child)
        return Adw.Clamp(maximum_size=380, child=box)

    def _save_protection(self):
        text = self.passcode.get_text()
        problem = ""
        if text != self.again.get_text():
            problem = "The passcodes do not match"
        elif text and len(text) < MIN_LENGTH:
            problem = f"Use at least {MIN_LENGTH} characters"
        self.problem.set_label(problem)
        self.problem.set_visible(bool(problem))
        if problem:
            return False
        if text:
            self.app.passcode.set(text)
            self.app.passcode_changed()
            for row in (self.passcode, self.again):
                row.set_text("")
        self.app.set_autostart(self.autostart.get_active())
        return True

    def _ready(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        radar = Radar(size=220)
        radar.finish()
        self.ready_title = Gtk.Label(wrap=True, css_classes=["setup-title"],
                                     justify=Gtk.Justification.CENTER)
        self.ready_text = Gtk.Label(wrap=True, css_classes=["dim-label"],
                                    justify=Gtk.Justification.CENTER)
        for child in (radar, self.ready_title, self.ready_text):
            box.append(child)
        return box
