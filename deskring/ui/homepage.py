"""The Home page: what needs attention, and the people called most easily from here."""
from datetime import date, datetime, timedelta

from gi.repository import Adw, Gtk

from .compat import wrap_box
from ..phone.contacts import number_key
from ..phone.messages import can_reply, conversation_key
from .messagespage import ConversationRow, time_text
from .pictures import picture
from .radar import Radar
from ..reminders import reminder_menu, time_text as reminder_time

DAYS = 7  # a missed call is worth returning this long
FAVORITES, CALLS, MESSAGES, NOTIFICATIONS = 8, 4, 3, 3


def calls_to_return(history, dismissed, now):
    """[(newest entry, how often)] of the missed calls with no call to or from that number
    since. history is newest first; dismissed is {number key: time}."""
    since, settled, found = (now - timedelta(days=DAYS)).isoformat(), set(), {}
    for h in history:
        key = number_key(h.number)
        if not key or key in settled:
            continue
        if h.direction != "missed":
            settled.add(key)
        elif h.when >= since and h.when > dismissed.get(key, ""):
            newest, count = found.get(key, (h, 0))
            found[key] = newest, count + 1
    return list(found.values())


def headline(calls, messages):
    parts = [f"{n} {what}{'' if n == 1 else 's'}" for n, what in (
        (calls, "call"), (messages, "new message")) if n]
    if not parts:
        return "You're all caught up"
    return " and ".join(parts).replace(" call", " missed call")


class HomePage(Adw.Bin):
    def __init__(self, app, window):
        super().__init__()
        self.app, self.window = app, window
        self._drawn = None
        self.title = Gtk.Label(xalign=0, wrap=True, css_classes=["home-title"])
        self.day = Gtk.Label(xalign=0, css_classes=["caption", "dim-label"])
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_bottom=4)
        top.append(self.day)
        top.append(self.title)
        self.sections = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=10,
                          margin_bottom=20, margin_start=16, margin_end=16)
        content.append(top)
        content.append(self.sections)
        busy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                       valign=Gtk.Align.CENTER)
        busy.append(Radar())
        self.doing = Gtk.Label(css_classes=["title-2"])
        self.doing.set_wrap(True)
        self.doing.set_justify(Gtk.Justification.CENTER)
        busy.append(self.doing)
        self.connect_button = Gtk.Button(label="Connect phone", halign=Gtk.Align.CENTER,
                                         css_classes=["pill", "suggested-action"])
        self.connect_button.connect("clicked", lambda *_: app.connect_phone_dialog())
        self.pages = Gtk.Stack(hhomogeneous=False)
        for name, page in (
                ("content", Gtk.ScrolledWindow(child=Adw.Clamp(child=content, maximum_size=720),
                                               hscrollbar_policy=Gtk.PolicyType.NEVER)),
                ("busy", busy),
                ("empty", Adw.StatusPage(
                    icon_name="phone-symbolic", title="Nothing here yet",
                    description="Calls and messages that need you appear here when your phone "
                                "is connected",
                    child=self.connect_button, css_classes=["compact"]))):
            self.pages.add_named(page, name)
        self.set_child(self.pages)
        self.connect("map", self.update)
        app.connect("state-changed", self.update)

    def update(self, *_):
        if not self.get_mapped():
            return  # drawn when it is shown
        app, now = self.app, datetime.now()
        calls = calls_to_return(app.book.history, app.config["returned"], now)
        chats = app.messages.conversations if app.config["messages"] else []
        lately = (now - timedelta(days=1)).isoformat()
        new = sum(m.when >= lately for c in chats for m in c.unread)
        favorites = self.window.favorite_people()
        notices = sorted((r.notification for r in self.window.notifications.rows.values()),
                         key=lambda n: n.time, reverse=True)
        loaded = app.book.contacts or app.book.history or chats or notices
        waiting = app.waiting_for("calls") or app.waiting_for("messages")
        self.doing.set_label(waiting)
        self.connect_button.set_visible(not app.phones.paired and not app.telephony.gateways)
        self.pages.set_visible_child_name(
            "content" if loaded else "busy" if waiting else "empty")
        self.day.set_label(f"{now:%A}, {now.day} {now:%B}")
        self.title.set_label(headline(len(calls), new))

        names = [app.book.name_for(h.number) or h.name or h.number for h, _n in calls]
        people = [self.window.messages.name_for(c) for c in chats[:MESSAGES]]
        ready = app.messages.state == "ready"
        drawn = (now.date(), calls, names, ready, chats[:MESSAGES], people,
                 [(i.name, i.numbers) for i in favorites],
                 [(n.id, n.time, n.title, n.text) for n in notices[:NOTIFICATIONS]],
                 len(notices), [app.reminder(h.number) for h, _n in calls], app.asks_support)
        if drawn == self._drawn:  # leaves the focus where it is
            return
        self._drawn = drawn
        while child := self.sections.get_first_child():
            self.sections.remove(child)
        if favorites:
            strip = wrap_box(child_spacing=4, line_spacing=4)
            for item in favorites:
                strip.append(self._person(item))
            self._section("Favorites", "favorites", strip)
        if calls:
            self._section("Calls to return", "recents", self._rows([
                self._call(h, count, name, ready)
                for (h, count), name in zip(calls[:CALLS], names)]))
        if app.asks_support:
            self.sections.append(self._support())
        if chats:
            rows = self._rows([ConversationRow(c, name, picture(app.book, name, c.address))
                               for c, name in zip(chats[:MESSAGES], people)])
            rows.connect("row-activated", lambda _l, row: self.write(row.key))
            self._section("Messages", "messages", rows)
        if notices:
            rows = self._rows([self._notice(n) for n in notices[:NOTIFICATIONS]])
            rows.connect("row-activated", lambda *_: self._go("notifications"))
            self._section("Notifications", "notifications", rows)

    def _go(self, page):
        self.window.stack.set_visible_child_name(page)

    def write(self, key, address=""):
        self._go("messages")
        self.window.messages.show(key, address)

    def _section(self, title, page, child):
        top = Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=title, xalign=0, hexpand=True, css_classes=["heading"]))
        more = Gtk.Button(label="See all", css_classes=["flat", "see-all"])
        more.connect("clicked", lambda *_: self._go(page))
        top.append(more)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(top)
        box.append(child)
        self.sections.append(box)

    @staticmethod
    def _rows(rows):
        found = Gtk.ListBox(css_classes=["card", "home-rows"],
                            selection_mode=Gtk.SelectionMode.NONE)
        for row in rows:
            found.append(row)
        return found

    def _support(self):
        """Shown once, until either button is pressed."""
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.append(Gtk.Label(label=f"{self.app.config['support']['calls']} calls with Deskring",
                              xalign=0, wrap=True, css_classes=["heading"]))
        text.append(Gtk.Label(label="If it is useful to you, you can buy me a coffee.",
                              xalign=0, wrap=True, css_classes=["caption", "dim-label"]))
        top = Gtk.Box(spacing=12)
        top.append(Gtk.Image(icon_name="emote-love-symbolic", pixel_size=20))
        top.append(text)
        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        for label, look, then in (("No thanks", "flat", None),
                                  ("Support", "suggested-action", "app.support")):
            button = Gtk.Button(label=label, css_classes=[look])

            def pressed(_b, action=then):
                self.app.support_asked()
                if action:
                    self.activate_action(action)
            button.connect("clicked", pressed)
            buttons.append(button)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                       css_classes=["card", "support", "support-card"])
        card.append(top)
        card.append(buttons)
        return card

    def _person(self, item):
        face = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        face.append(Adw.Avatar(size=48, text=item.name, show_initials=True,
                               custom_image=self.window.picture(item)))
        face.append(Gtk.Label(label=item.name.split()[0], ellipsize=3, max_width_chars=8,
                              width_chars=8, css_classes=["caption"]))
        button = Gtk.Button(child=face, tooltip_text=f"Call {item.name}",
                            css_classes=["flat", "home-person"])
        button.connect("clicked", lambda b: self.window.call_person(b, item))
        return button

    def _line(self, name, initials, title, subtitle, icon="", photo=None):
        """A row's content, to which buttons can be added."""
        line = Gtk.Box(spacing=12)
        line.append(Adw.Avatar(size=40, text=name, show_initials=initials,
                               custom_image=photo))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True,
                       valign=Gtk.Align.CENTER)
        text.append(Gtk.Label(label=title, xalign=0, ellipsize=3, css_classes=["heading"]))
        under = Gtk.Box(spacing=6)
        if icon:
            under.append(Gtk.Image(icon_name=icon, pixel_size=12, css_classes=["missed"]))
        under.append(Gtk.Label(label=subtitle, xalign=0, ellipsize=3,
                               css_classes=["caption", "dim-label"]))
        text.append(under)
        line.append(text)
        return line

    def _call(self, h, count, name, can_write):
        when = datetime.fromisoformat(h.when)
        day = time_text(h.when)
        missed = day if when.date() == date.today() else f"{day}, {when:%H:%M}"
        reminder = self.app.reminder(h.number)
        if reminder:
            missed += f" · Reminder: {reminder_time(reminder['at'], datetime.now())}"
        line = self._line(name, name != h.number, f"{name} ({count})" if count > 1 else name,
                          missed, "call-missed-symbolic",
                          picture(self.app.book, name, h.number))
        buttons = [("object-select-symbolic", "No need to return",
                    lambda *_: self.app.dismiss_missed(h)),
                   ("call-start-symbolic", f"Call {name}", lambda *_: self.app.dial(h.number))]
        buttons.insert(1, ("alarm-symbolic", "Remind me to call back", lambda b: reminder_menu(
            self.app, b, h.number, name, h.when)))
        if can_write and can_reply(h.number):
            buttons.insert(2, ("mail-unread-symbolic", f"Write to {name}", lambda *_: self.write(
                conversation_key(h.number), h.number)))
        actions = Gtk.Box(spacing=2, valign=Gtk.Align.CENTER)
        for icon, tip, run in buttons:
            button = Gtk.Button(icon_name=icon, tooltip_text=tip, css_classes=[
                "flat", "circular", *(["row-call"] if icon.startswith("call") else
                                       ["reminding"] if icon.startswith("alarm") and reminder
                                       else [])])
            button.connect("clicked", run)
            actions.append(button)
        line.append(actions)
        return Gtk.ListBoxRow(child=line, activatable=False, focusable=False)

    def _notice(self, n):
        text = " ".join((n.text or "").split())
        line = self._line(n.app, True, n.title or n.app,
                          " · ".join(t for t in (n.app if n.title else "", text[:200]) if t))
        when = datetime.fromtimestamp(n.time).isoformat()
        line.append(Gtk.Label(label=time_text(when), valign=Gtk.Align.START, margin_top=4,
                              css_classes=["caption", "dim-label", "numeric"]))
        return Gtk.ListBoxRow(child=line)
