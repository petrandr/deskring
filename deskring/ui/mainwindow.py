"""Main window: recent calls, contacts, the keypad and notifications."""
from datetime import date, datetime

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from .callwindow import keypad
from .compat import choice, spinner
from ..phone.contacts import clean_number, digits, number_key
from .homepage import FAVORITES, HomePage, calls_to_return
from .letters import LetterStrip, letter_of, plain
from .lockpage import LockPage
from .messagespage import MessagesPage, NewMessageDialog
from .notifications import NotificationsPage
from .pictures import picture
from .radar import Radar
from ..quiet import MORNING
from ..edition import NAME
from ..reminders import reminder_menu, time_text
from .recordingspage import RecordingsPage
from .setup import SetupPage
from ..words import battery_text, day_text

DIRECTIONS = {"missed": ("call-missed-symbolic", "Missed"),
              "received": ("call-incoming-symbolic", "Incoming"),
              "dialed": ("call-outgoing-symbolic", "Outgoing")}
NARROW, MEDIUM = 620, 800


class Item(GObject.Object):
    """A row: a person, or one or more calls with the same person."""
    # A favorite; for a missed call, that there is a reminder to call back.
    marked = GObject.Property(type=bool, default=False)

    def __init__(self, title, subtitle, numbers, section, order, icon="", missed=False,
                 trailing="", initials=True, count=1, when=""):
        super().__init__()
        self.name, self.subtitle, self.section = title, subtitle, section
        self.title = f"{title} ({count})" if count > 1 else title
        self.numbers = numbers  # [(number, kind)]
        self.when = when  # of a call
        self.order, self.icon, self.missed = order, icon, missed
        self.trailing, self.initials = trailing, initials
        self.search = " ".join([title, *(n for n, _k in numbers)]).casefold()
        self.digits = [digits(n) for n, _k in numbers]


def call_items(book, today=None):
    """Recent calls, with repeated ones on the same day folded into one row."""
    today = today or date.today()
    groups = []
    for h in book.history:
        when = datetime.fromisoformat(h.when) if h.when else None
        key = (when and when.date(), number_key(h.number), h.direction == "missed")
        if groups and groups[-1][0] == key:
            groups[-1][2].append(h)
        else:
            groups.append((key, when, [h]))
    items, days = [], {}
    for order, ((day, _number, missed), when, calls) in enumerate(groups):
        h = calls[0]
        name = book.name_for(h.number) or h.name
        icon, label = DIRECTIONS.get(h.direction, DIRECTIONS["received"])
        section = (days.setdefault(day, len(days)), day_text(day, today) if day else "Earlier")
        items.append(Item(
            name or h.number or "Private number",
            " · ".join(filter(None, (label, h.number if name else ""))),
            [(h.number, "")] if h.number else [], section, order, icon, missed,
            f"{when:%H:%M}" if when else "", bool(name), len(calls), h.when))
    return items


def contact_items(book):
    people = {}
    for c in book.contacts:
        people.setdefault(c.name, []).append((c.number, c.kind))
    items, letters = [], {}
    for order, (name, numbers) in enumerate(sorted(
            people.items(), key=lambda p: (letter_of(p[0]) == "#", plain(p[0])))):
        # The same number is often stored twice, written differently.
        numbers = list({number_key(n): (n, k) for n, k in reversed(numbers)}.values())[::-1]
        letter = letter_of(name)
        number, kind = numbers[0]
        subtitle = (f"{len(numbers)} numbers" if len(numbers) > 1
                    else " · ".join(filter(None, (kind, number))))
        items.append(Item(name, subtitle, numbers,
                          (letters.setdefault(letter, len(letters)), letter), order))
    return items


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=NAME, default_width=860,
                         default_height=640, width_request=360, height_request=480,
                         hide_on_close=True)
        self.app = app
        self.focus_before = self.new_message = None  # from before the lock
        self.lettered = set()  # the filled rows of Contacts
        self.stack = Adw.ViewStack(vexpand=True)
        self.quiet_menu, self.quiet_buttons, self.quiet_shown = Gio.Menu(), [], None
        self.notifications = NotificationsPage(app)
        self.messages = Adw.Bin()  # filled below: the page reports to this window
        self.home = HomePage(app, self)
        for name, title, icon, page in (
                ("home", "Home", "go-home-symbolic", self.home),
                ("recents", "Calls", "call-start-symbolic", self._recents_page()),
                ("keypad", "Keypad", "input-dialpad-symbolic", Gtk.ScrolledWindow(
                    child=self._keypad_page(), hscrollbar_policy=Gtk.PolicyType.NEVER)),
                ("favorites", "Favorites", "starred-symbolic", self._favorites_page()),
                ("contacts", "Contacts", "system-users-symbolic", self._contacts_page()),
                ("messages", "Messages", "mail-unread-symbolic", self.messages),
                ("notifications", "Notifications", "preferences-system-notifications-symbolic",
                 self.notifications)):
            self.stack.add_titled_with_icon(page, name, title, icon)

        self.split = Adw.OverlaySplitView(
            sidebar=self._sidebar(), content=self._content(), min_sidebar_width=220,
            max_sidebar_width=240, sidebar_width_fraction=0.28)
        # Apart from the pages of every day: not in their list nor, until it is open, a tab.
        self.support = self.stack.add_titled_with_icon(
            self._support_page(), "support", "Support Deskring", "emote-love-symbolic")
        self.support.set_visible(False)
        self.messages.set_child(MessagesPage(app, self))
        self.messages = self.messages.get_child()
        self.lock_page = LockPage(app.passcode, app.unlock)
        # No fade: locking must hide everything at once. A hidden page must not set the width.
        self.pages = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        self.pages.add_named(self.split, "app")
        self.pages.add_named(self.lock_page, "locked")
        self.setup = SetupPage(app)
        self.pages.add_named(self.setup, "setup")
        medium = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {MEDIUM}sp"))
        medium.add_setter(self.messages.split, "collapsed", True)
        self.add_breakpoint(medium)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {NARROW}sp"))
        for target, name, value in ((self.split, "collapsed", True),
                                    (self.split, "show-sidebar", False),
                                    (self.switcher, "reveal", True),
                                    (self.narrow_menu, "visible", True),
                                    (self.narrow_quiet, "visible", True),
                                    (self.setup.progress, "visible", False),
                                    (self.messages.split, "collapsed", True)):
            narrow.add_setter(target, name, value)
        self.add_breakpoint(narrow)
        self.show_home()
        self.toasts = Adw.ToastOverlay(child=self.pages)
        self.set_content(self.toasts)
        self.connect("close-request", lambda *_: app.lock() and False)
        activity = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        activity.connect("event", lambda *_: app.touch() and False)
        self.add_controller(activity)
        self.stack.connect("notify::visible-child-name", self._page_changed)
        app.connect("state-changed", self._show_waiting)
        self.connect("notify::is-active", lambda *_: (
            self.messages.seen(), self._calls_opened(), self.home.update()))
        self._page_changed()

    def show_home(self):
        self.pages.set_visible_child_name(
            "locked" if self.app.locked else "app" if self.app.config["setup"] else "setup")

    def show_greeting(self):
        name, hour = self.app.config["name"], datetime.now().hour
        self.greeting.set_visible(bool(name))
        self.hello.set_label("Good morning" if 5 <= hour < 12 else
                             "Good afternoon" if 12 <= hour < 18 else "Good evening")
        self.who.set_label(name)

    # Frame

    def _menu_button(self, narrow=False, **options):
        menu = Gio.Menu()
        if narrow:  # without the sidebar and its switch
            menu.append("Silent", "app.silent")
        menu.append("Refresh from phone", "app.sync")
        menu.append("Connection", "app.connection")
        menu.append("Preferences", "app.preferences")
        support = Gio.Menu()
        support.append("Save problem report…", "app.report")
        support.append("Support Deskring", "app.support")
        support.append(f"About {NAME}", "app.about")
        menu.append_section(None, support)
        end = Gio.Menu()
        end.append("Lock now", "app.lock")
        end.append("Quit and stop call alerts", "app.quit")
        menu.append_section(None, end)
        return Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                              tooltip_text="Menu", **options)

    def _quiet_button(self, **options):
        """Chooses for how long not to be disturbed."""
        button = Gtk.MenuButton(menu_model=self.quiet_menu, **options)
        self.quiet_buttons.append(button)
        return button

    def show_quiet(self, text):
        if text == self.quiet_shown:
            return
        self.quiet_shown = text
        self.quiet_menu.remove_all()
        if text:
            self.quiet_menu.append("Turn off", "app.quiet::off")
        times = Gio.Menu()
        for label, choice in (("For 30 minutes", "30"), ("For 1 hour", "60"),
                              ("For 3 hours", "180"), (f"Until {MORNING}:00", "morning"),
                              ("Until I turn it off", "on")):
            times.append(label, f"app.quiet::{choice}")
        self.quiet_menu.append_section(text or "Do not disturb", times)
        more = Gio.Menu()
        more.append("Daily schedule…", "app.preferences")
        self.quiet_menu.append_section(None, more)
        for button in self.quiet_buttons:
            button.set_icon_name("notifications-disabled-symbolic" if text else
                                 "preferences-system-notifications-symbolic")
            button.set_tooltip_text(text or "Do not disturb is off")
            button.set_css_classes(["quiet-on"] if text else [])
        self.quiet_line.set_visible(bool(text))
        self.quiet_label.set_label(text)

    def _sidebar(self):
        self.side_rows = {}
        self.side = Gtk.ListBox(css_classes=["navigation-sidebar"], vexpand=True)
        pages = self.stack.get_pages()
        for i in range(pages.get_n_items()):
            page = pages.get_item(i)
            line = Gtk.Box(spacing=12)
            line.append(Gtk.Image(icon_name=page.get_icon_name()))
            line.append(Gtk.Label(label=page.get_title(), xalign=0, hexpand=True))
            row = Gtk.ListBoxRow(child=line, css_classes=["side-row"])
            row.name = page.get_name()
            row.count = Gtk.Label(css_classes=["count"], valign=Gtk.Align.CENTER, visible=False)
            line.append(row.count)
            row.waiting = spinner(visible=False, valign=Gtk.Align.CENTER, width_request=16,
                                  height_request=16)
            line.append(row.waiting)
            self.side.append(row)
            self.side_rows[row.name] = row
        self.side.connect("row-selected", lambda _l, row: row and
                          self.stack.set_visible_child_name(row.name))
        # A click, unlike the arrow keys, leaves the sidebar for the page.
        self.side.connect("row-activated", lambda *_: self._focus_page())

        self.phone_name = Gtk.Label(xalign=0, ellipsize=3, hexpand=True, css_classes=["heading"])
        self.battery = Gtk.Box(spacing=4, visible=False, css_classes=["caption"])
        self.battery_icon = Gtk.Image(pixel_size=16)
        self.battery_label = Gtk.Label(css_classes=["numeric"])
        self.battery.append(self.battery_icon)
        self.battery.append(self.battery_label)
        name = Gtk.Box(spacing=8)
        name.append(self.phone_name)
        name.append(self.battery)
        lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        lines.append(name)
        self.phone_states = {}
        for key in ("calls", "notifications"):
            line = Gtk.Box(spacing=8)
            dot = Gtk.Box(css_classes=["dot"], valign=Gtk.Align.CENTER)
            label = Gtk.Label(xalign=0, ellipsize=3, hexpand=True, css_classes=["caption"])
            line.append(dot)
            line.append(label)
            lines.append(line)
            self.phone_states[key] = (dot, label)
        self.quiet_line = Gtk.Box(spacing=6, visible=False, css_classes=["quiet-on"])
        self.quiet_line.append(Gtk.Image(icon_name="notifications-disabled-symbolic", pixel_size=12))
        self.quiet_label = Gtk.Label(xalign=0, wrap=True, css_classes=["caption"])
        self.quiet_line.append(self.quiet_label)
        lines.append(self.quiet_line)
        card = Gtk.Box(spacing=12)
        card.append(Gtk.Image(icon_name="phone-symbolic", pixel_size=24,
                              valign=Gtk.Align.START, margin_top=2))
        card.append(lines)

        self.hello = Gtk.Label(xalign=0, css_classes=["caption", "dim-label"])
        self.who = Gtk.Label(xalign=0, ellipsize=3, css_classes=["who"])
        self.greeting = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["greeting"])
        self.greeting.append(self.hello)
        self.greeting.append(self.who)
        self.show_greeting()
        above = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        above.append(self.greeting)
        above.append(self.side)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        # Scrolls in a low window, which would otherwise cut off what is below, or the tabs.
        content.append(Gtk.ScrolledWindow(child=above, vexpand=True,
                                          hscrollbar_policy=Gtk.PolicyType.NEVER))
        content.append(self._silent_line())
        view = Adw.ToolbarView(content=content)
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title=NAME))
        header.pack_end(self._menu_button(primary=True))
        header.pack_start(self._quiet_button())
        view.add_top_bar(header)
        view.add_bottom_bar(Gtk.Button(
            child=card, action_name="app.connection", tooltip_text="Connection details",
            css_classes=["flat", "phone-card"]))
        return view

    def show_silent(self, text):
        self.silent_why.set_visible(bool(text))
        self.silent_why.set_label(text)

    def _silent_line(self):
        """A switch where all of the line can be clicked."""
        line = Gtk.Box(spacing=12)
        icon = Gtk.Image()
        line.append(icon)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                       valign=Gtk.Align.CENTER)
        text.append(Gtk.Label(label="Silent", xalign=0))
        self.silent_why = Gtk.Label(xalign=0, wrap=True, visible=False,
                                    css_classes=["caption", "dim-label"])
        text.append(self.silent_why)
        line.append(text)
        switch = Gtk.Switch(can_target=False, can_focus=False, valign=Gtk.Align.CENTER)
        line.append(switch)
        button = Gtk.ToggleButton(
            child=line, css_classes=["flat", "silent-line"],
            tooltip_text="Calls and messages are shown, without a sound on this computer")

        def show(*_):
            switch.set_active(button.get_active())
            icon.set_from_icon_name("audio-volume-muted-symbolic" if button.get_active()
                                    else "audio-volume-high-symbolic")
        button.connect("notify::active", show)
        button.set_action_name("app.silent")
        show()
        return button

    def _content(self):
        self.page_title = Adw.WindowTitle()
        header = Adw.HeaderBar(title_widget=self.page_title)
        self.narrow_menu = self._menu_button(narrow=True, visible=False)
        header.pack_end(self.narrow_menu)
        self.narrow_quiet = self._quiet_button(visible=False)
        header.pack_start(self.narrow_quiet)
        self.banner = Adw.Banner()
        self.banner.connect("button-clicked", lambda *_: self.app.banner_clicked())
        self.switcher = Adw.ViewSwitcherBar(stack=self.stack)
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(header)
        view.add_top_bar(self.banner)
        view.add_bottom_bar(self.switcher)
        return view

    def _page_changed(self, *_):
        name = self.stack.get_visible_child_name()
        self.page_title.set_title(self.stack.get_page(self.stack.get_visible_child()).get_title())
        self.side.select_row(self.side_rows.get(name))
        self.support.set_visible(name == "support")
        self._calls_opened()
        if not self.side.get_focus_child():  # arrow keys are moving through the sidebar
            self._focus_page()

    def show_support(self):
        self.support.set_visible(True)
        self.stack.set_visible_child_name("support")

    def _support_page(self):
        donate = Gtk.Button(label="Buy me a coffee on Ko-fi", action_name="app.donate",
                            halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        note = Gtk.Label(label="Opens Ko-fi in your browser. Deskring never sees your "
                         "payment details.", wrap=True, justify=Gtk.Justification.CENTER,
                         css_classes=["caption", "dim-label"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.append(donate)
        box.append(note)
        return Adw.StatusPage(
            icon_name="emote-love-symbolic", title="Enjoying Deskring?", child=box,
            css_classes=["support"],
            description="Deskring is free and has no ads. If it is useful to you, a coffee "
            "helps me keep improving it. Everything works the same either way.")

    def _focus_page(self):
        def focus():
            if self.stack.get_visible_child_name() == "keypad" and not self.app.locked:
                self.entry.grab_focus_without_selecting()
                self.entry.set_position(-1)
            return GLib.SOURCE_REMOVE
        GLib.idle_add(focus)  # after the clicked row or tab has taken the focus

    def set_locked(self, locked):
        """The lock hides everything, and unlocking brings it back as it was."""
        if locked:
            self.focus_before, self.new_message = self.get_focus(), None
            for dialog in list(self.get_dialogs()):
                if isinstance(dialog, NewMessageDialog):
                    self.new_message = dialog.query.get_text()
                dialog.force_close()
            self.show_home()
            self.lock_page.reset()
        else:
            self.show_home()
            self._page_changed()
            GLib.idle_add(self._resume)

    def _resume(self):
        focus, self.focus_before = self.focus_before, None
        text, self.new_message = self.new_message, None
        if not self.app.locked:
            if focus and focus.get_mapped():
                focus.grab_focus()
            if text is not None and self.messages.get_mapped():
                self.messages.write_new(text)
        return GLib.SOURCE_REMOVE

    # Lists

    def _recents_page(self):
        self.only_missed = Gtk.CustomFilter.new(
            lambda item: item.missed or self.filter.get_active_name() != "missed")
        self.filter = choice(
            (("all", "All"), ("missed", "Missed"), ("recorded", "Recorded")), "all",
            halign=Gtk.Align.CENTER, margin_top=6, margin_bottom=6)
        self.recents, calls = self._list_page(
            None, self.only_missed, "call-start-symbolic", "No calls to show",
            "Your phone's calls appear here when it is connected")
        self.recordings = RecordingsPage(self.app)
        views = Gtk.Stack(vexpand=True)
        views.add_named(calls, "calls")
        views.add_named(self.recordings, "recorded")

        def chosen(*_):
            recorded = self.filter.get_active_name() == "recorded"
            views.set_visible_child_name("recorded" if recorded else "calls")
            if not recorded:
                self.only_missed.changed(Gtk.FilterChange.DIFFERENT)
        self.filter.connect("notify::active-name", chosen)
        dial = Gtk.Button(valign=Gtk.Align.CENTER, margin_start=10,
                          css_classes=["suggested-action", "to-keypad"],
                          tooltip_text="Call a number with the keypad",
                          child=Adw.ButtonContent(icon_name="input-dialpad-symbolic",
                                                  label="Dial"))
        dial.connect("clicked", lambda *_: self.stack.set_visible_child_name("keypad"))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(Adw.Clamp(maximum_size=760, child=Gtk.CenterBox(
            center_widget=self.filter, end_widget=dial, margin_start=14, margin_end=14)))
        page.append(views)
        return page

    def _contacts_page(self):
        self.query = Gtk.SearchEntry(placeholder_text="Search name or number")

        def matches(item):
            text = self.query.get_text().strip().casefold()
            number = digits(text)
            return text in item.search or bool(number and any(number in d for d in item.digits))
        wanted = Gtk.CustomFilter.new(matches)

        def search(*_):
            wanted.changed(Gtk.FilterChange.DIFFERENT)
            if self.shown_contacts.get_n_items():
                self.contact_rows.scroll_to(0, Gtk.ListScrollFlags.NONE, None)
        self.query.connect("search-changed", search)
        field = Adw.Clamp(child=self.query, maximum_size=420, margin_top=6, margin_bottom=6,
                           margin_start=16, margin_end=16)
        self.contacts, page = self._list_page(
            field, wanted, "system-users-symbolic", "No contacts to show",
            "Your phone's contacts appear here when it is connected", letters=True)
        return page

    def _list_page(self, top, wanted, icon, empty_title, empty_text, letters=False):
        """letters: beside the rows, with a strip to jump to one, instead of headings"""
        store = Gio.ListStore(item_type=Item)

        def compare(key):
            return Gtk.CustomSorter.new(lambda a, b, _d: (key(a) > key(b)) - (key(a) < key(b)))
        model = Gtk.FilterListModel(filter=wanted, model=Gtk.SortListModel(
            model=store, sorter=compare(lambda i: i.order),
            section_sorter=compare(lambda i: i.section[0])))
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._row_setup, letters)
        factory.connect("bind", self._row_bind)
        factory.connect("unbind", self._row_unbind)
        headers = Gtk.SignalListItemFactory()
        headers.connect("setup", lambda _f, h: h.set_child(Gtk.Label(xalign=0)))
        headers.connect("bind", lambda _f, h: h.get_child().set_label(h.get_item().section[1]))
        # GTK guesses the height of rows out of sight. Headings, which are lower than rows,
        # make it guess wrong in a long list, and scrolling then jumps at each of them.
        rows = Gtk.ListView(model=Gtk.NoSelection(model=model), factory=factory,
                            header_factory=None if letters else headers, css_classes=["people"])
        pages = Gtk.Stack(vexpand=True)
        scroller = Gtk.ScrolledWindow(child=Adw.ClampScrollable(child=rows, maximum_size=760),
                                      hscrollbar_policy=Gtk.PolicyType.NEVER)
        pages.add_named(self._with_letters(scroller, model) if letters else scroller, "list")
        connect = Gtk.Button(label="Connect phone", halign=Gtk.Align.CENTER,
                             css_classes=["pill", "suggested-action"])
        connect.connect("clicked", lambda *_: self.app.connect_phone_dialog())
        pages.add_named(Adw.StatusPage(icon_name=icon, title=empty_title, child=connect,
                                       description=empty_text, css_classes=["compact"]), "empty")
        busy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                       valign=Gtk.Align.CENTER)
        busy.append(Radar())
        doing = Gtk.Label(css_classes=["title-2"])
        busy.append(doing)
        pages.add_named(busy, "busy")

        def show_top(_rows, _clock, frames=[]):
            # New rows make the list settle on the first one, just below its heading.
            frames.append(1)
            if len(frames) < 3:
                return GLib.SOURCE_CONTINUE
            frames.clear()
            if scroller.get_vadjustment().get_value() < 60:
                scroller.get_vadjustment().set_value(0)
            return GLib.SOURCE_REMOVE

        def update(*_):
            app = self.app
            doing.set_label(f"Connecting to {app.connecting}…" if app.connecting
                            else "Loading from your phone…")
            connect.set_visible(not app.phones.paired and not app.telephony.gateways)
            pages.set_visible_child_name(
                "list" if model.get_n_items() else "busy" if not store.get_n_items() and (
                    app.connecting or app.syncing) else "empty")
        self.app.connect("state-changed", update)

        def changed(*_):
            update()
            rows.add_tick_callback(show_top)
        model.connect("items-changed", changed)
        changed()
        if letters:
            self.shown_contacts, self.contact_rows = model, rows
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        if top:
            box.append(top)
        box.append(pages)
        return store, box

    def _with_letters(self, scroller, model):
        place = scroller.get_vadjustment()

        def row_height():
            return place.get_upper() / max(model.get_n_items(), 1)  # they are all the same

        def jump(position):
            scroller.set_kinetic_scrolling(False)  # stops a scroll that is still running
            scroller.set_kinetic_scrolling(True)
            place.set_value(position * row_height())
        strip = LetterStrip(jump)

        def scrolled(*_):
            strip.set_visible(len(strip.starts) > 1 and place.get_upper() > place.get_page_size())
            strip.show_position(int(place.get_value() / (row_height() or 1) + 0.5))

        def changed(*_):
            starts = {}
            for position, item in enumerate(model):
                starts.setdefault(item.section[1], position)
            strip.set_letters(list(starts.items()))
            for cell in self.lettered:
                self._show_letter(cell)
            scrolled()
        model.connect("items-changed", changed)
        place.connect("value-changed", scrolled)
        place.connect("changed", scrolled)
        side = Gtk.Box()
        scroller.set_hexpand(True)
        side.append(scroller)
        side.append(strip)
        page = Gtk.Overlay(child=side)
        page.add_overlay(strip.bubble)
        return page

    def _show_letter(self, cell):
        """Beside the first person of each letter."""
        item, position = cell.get_item(), cell.get_position()
        above = self.shown_contacts.get_item(position - 1) if position else None
        cell.get_child().letter.set_label(
            "" if above and above.section == item.section else item.section[1])

    def _row_setup(self, _factory, cell, letters):
        row = Gtk.Box(spacing=14, margin_top=5, margin_bottom=5)
        row.shown = {}  # what _row_bind has set
        row.letter = Gtk.Label(width_request=20, css_classes=["letter"]) if letters else None
        if letters:
            row.append(row.letter)
        row.avatar = Adw.Avatar(size=40)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, spacing=2,
                       valign=Gtk.Align.CENTER)
        row.title = Gtk.Label(xalign=0, ellipsize=3)
        row.icon = Gtk.Image(pixel_size=12)
        row.subtitle = Gtk.Label(xalign=0, ellipsize=3, css_classes=["caption", "dim-label"])
        under = Gtk.Box(spacing=6)
        under.append(row.icon)
        under.append(row.subtitle)
        text.append(row.title)
        text.append(under)
        row.trailing = Gtk.Label(css_classes=["caption", "dim-label", "numeric"])
        row.call = Gtk.Button(icon_name="call-start-symbolic", valign=Gtk.Align.CENTER,
                              css_classes=["flat", "circular", "row-call"])
        row.call.connect("clicked", lambda button: self.call_person(button, cell.get_item()))
        row.star = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=["flat", "circular", "star"])
        row.star.connect("clicked", lambda button: self._star_clicked(button, cell.get_item()))
        for child in (row.avatar, text, row.trailing, row.star, row.call):
            row.append(child)
        cell.set_child(row)
        cell.set_activatable(False)

    def _row_bind(self, _factory, cell):
        row, item = cell.get_child(), cell.get_item()

        def put(what, set_it, value):
            # GTK fills rows again all the time while scrolling. Setting even the same style,
            # icon or tooltip makes it lay out the row anew, too slow for a smooth scroll.
            if row.shown.get(what, put) != value:
                row.shown[what] = value
                set_it(value)
        put("name", row.avatar.set_text, item.name)
        put("initials", row.avatar.set_show_initials, item.initials)
        put("photo", row.avatar.set_custom_image, self.picture(item))
        put("icon", row.icon.set_from_icon_name, item.icon)
        put("has icon", row.icon.set_visible, bool(item.icon))
        put("icon style", row.icon.set_css_classes, ["missed"] if item.missed else ["dim-label"])
        put("title", row.title.set_label, item.title)
        put("title style", row.title.set_css_classes,
            ["heading", *(["missed"] if item.missed else [])])
        put("subtitle", row.subtitle.set_label, item.subtitle)
        put("trailing", row.trailing.set_label, item.trailing)
        put("call", row.call.set_tooltip_text, f"Call {item.name}")
        put("can call", row.call.set_sensitive, bool(item.numbers))
        # Contacts have a star, missed calls a reminder in its place.
        put("has star", row.star.set_visible,
            not item.icon or item.missed and bool(item.numbers))

        def show_star(*_):
            on = item.marked
            if item.missed:
                reminder = on and self.app.reminder(item.numbers[0][0])
                icon, style = "alarm-symbolic", "set"
                tip = (f"Reminder: {time_text(reminder['at'], datetime.now())}" if reminder
                       else "Remind me to call back")
            else:
                icon, style = "starred-symbolic" if on else "non-starred-symbolic", "on"
                tip = "Remove from favorites" if on else "Add to favorites"
            put("star", row.star.set_icon_name, icon)
            put("star style", row.star.set_css_classes,
                ["flat", "circular", "star", *([style] if on else [])])
            put("star tip", row.star.set_tooltip_text, tip)
        row.watch = item, item.connect("notify::marked", show_star)
        show_star()
        if row.letter:
            self.lettered.add(cell)
            self._show_letter(cell)

    def _row_unbind(self, _factory, cell):
        item, handler = cell.get_child().watch
        item.disconnect(handler)
        self.lettered.discard(cell)

    def _star_clicked(self, button, item):
        if item.missed:
            return reminder_menu(self.app, button, item.numbers[0][0], item.name, item.when)
        self.app.set_favorite([n for n, _k in item.numbers], not item.marked)

    # Favorites

    def _favorites_page(self):
        self.cards = Gtk.FlowBox(
            homogeneous=True, min_children_per_line=2, max_children_per_line=4, row_spacing=12,
            column_spacing=12, selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START,
            margin_top=12, margin_bottom=14, margin_start=18, margin_end=18)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(self.cards)
        content.append(Gtk.Label(
            label="Favorites you add or remove here stay on this computer. "
            "Your phone's own favorites don't change.", wrap=True,
            justify=Gtk.Justification.CENTER, margin_start=18, margin_end=18, margin_bottom=18,
            css_classes=["caption", "dim-label"]))
        choose = Gtk.Button(label="Choose from contacts", halign=Gtk.Align.CENTER,
                            css_classes=["pill", "suggested-action"])
        choose.connect("clicked", lambda *_: self.stack.set_visible_child_name("contacts"))
        self.favorites = Gtk.Stack()
        self.favorites.add_named(Gtk.ScrolledWindow(
            child=Adw.Clamp(child=content, maximum_size=820),
            hscrollbar_policy=Gtk.PolicyType.NEVER), "list")
        self.favorites.add_named(Adw.StatusPage(
            icon_name="starred-symbolic", title="No favorites yet", child=choose,
            description="Contacts you star here or on your phone appear on this page. "
            "Stars you add here are not added on the phone.",
            css_classes=["compact"]), "empty")
        self.favorites.set_visible_child_name("empty")
        return self.favorites

    def _card(self, item):
        face = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        face.append(Adw.Avatar(size=72, text=item.name, show_initials=True, margin_bottom=8,
                               custom_image=self.picture(item)))
        face.append(Gtk.Label(label=item.name, ellipsize=3, max_width_chars=14,
                              css_classes=["heading"]))
        face.append(Gtk.Label(label=item.subtitle, ellipsize=3, max_width_chars=16,
                              css_classes=["caption", "dim-label"]))
        call = Gtk.Button(child=face, tooltip_text=f"Call {item.name}",
                          css_classes=["card", "person"])
        call.connect("clicked", lambda b: self.call_person(b, item))
        star = Gtk.Button(icon_name="starred-symbolic", halign=Gtk.Align.END,
                          valign=Gtk.Align.START, margin_top=6, margin_end=6,
                          tooltip_text="Remove from favorites",
                          css_classes=["flat", "circular", "star", "on"])
        star.connect("clicked", lambda *_: self._toggle_favorite(item))
        card = Gtk.Overlay(child=call)
        card.add_overlay(star)
        return Gtk.FlowBoxChild(child=card, focusable=False)

    def show_reminders(self):
        for item in self.recents:
            if item.missed and item.numbers:
                on = bool(self.app.reminder(item.numbers[0][0]))
                if on or item.marked:  # also when only its time has changed
                    item.marked = on
        self.home.update()

    def show_favorites(self):
        self.cards.remove_all()
        found = False
        for item in self.contacts:
            on = self.app.is_favorite([n for n, _k in item.numbers])
            if on != item.marked:
                item.marked = on
            if on:
                found = True
                self.cards.append(self._card(item))
        self.favorites.set_visible_child_name("list" if found else "empty")
        self.home.update()
        self.app.show_tray()

    def picture(self, item):
        return picture(self.app.book, item.name, *(n for n, _k in item.numbers))

    def favorite_people(self):
        """Those that Home and the panel menu have room for."""
        return [i for i in self.contacts if i.marked][:FAVORITES]

    def call_person(self, button, item):
        if len(item.numbers) == 1:
            return self.app.dial(item.numbers[0][0])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        popover = Gtk.Popover(child=box, css_classes=["menu"])
        for number, kind in item.numbers:
            line = Gtk.Box(spacing=18)
            line.append(Gtk.Label(label=number, xalign=0, hexpand=True, css_classes=["numeric"]))
            line.append(Gtk.Label(label=kind, css_classes=["caption", "dim-label"]))
            choice = Gtk.Button(child=line, css_classes=["flat"])

            def chosen(_b, n=number):
                popover.popdown()
                self.app.dial(n)
            choice.connect("clicked", chosen)
            box.append(choice)
        popover.set_parent(button)
        # Unparented later: doing it while closing would cancel the click.
        popover.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        popover.popup()

    # Keypad

    def _keypad_page(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, width_request=300,
                      margin_top=6, margin_bottom=12)
        self.entry = Gtk.Entry(placeholder_text="Type or paste a number", xalign=0.5,
                               input_purpose=Gtk.InputPurpose.PHONE,
                               css_classes=["number", "numeric"],
                               secondary_icon_tooltip_text="Delete")
        suggestion = Gtk.Button(css_classes=["flat", "suggestion"], halign=Gtk.Align.CENTER)
        call = Gtk.Button(icon_name="call-start-symbolic", tooltip_text="Call",
                          halign=Gtk.Align.CENTER, margin_top=8,
                          css_classes=["answer", "dial"])

        def changed(*_):
            text = self.entry.get_text()
            number = clean_number(text)
            call.set_sensitive(bool(number))
            self.entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY,
                                               "edit-clear-symbolic" if text else None)
            self.suggested = self._suggest(text)
            suggestion.set_label(f"{self.suggested[0]}  ·  {self.suggested[1]}"
                                 if self.suggested else " ")
            suggestion.set_sensitive(bool(self.suggested))
            suggestion.set_opacity(1 if self.suggested else 0)

        def typed(_controller, value, _code, state):
            if not state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
                self.app.key_pressed(chr(Gdk.keyval_to_unicode(value)))
            return False
        typing = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        typing.connect("key-pressed", typed)
        self.entry.add_controller(typing)

        def press(key):
            self.app.key_pressed(key)
            at = self.entry.get_position()
            self.entry.insert_text(key, at)
            self.entry.set_position(at + 1)
        self.entry.connect("icon-press", lambda e, _i: e.set_text(""))
        self.entry.connect("changed", changed)
        self.entry.connect("activate", lambda *_: self.app.dial(self.entry.get_text()))
        call.connect("clicked", lambda *_: self.app.dial(self.entry.get_text()))
        suggestion.connect("clicked", lambda *_: self.show_number(self.suggested[1]))
        changed()
        for child in (self.entry, suggestion, keypad(press), call):
            box.append(child)
        return box

    def _suggest(self, text):
        """The contact being typed, by number or by name."""
        number, name = digits(text), text.strip().casefold()
        for c in self.app.book.contacts:
            if (len(number) >= 3 and number in digits(c.number)
                    or len(name) >= 2 and name[0].isalpha() and name in c.name.casefold()):
                return c.name, c.number
        return None

    # What the app shows here

    def _show_count(self, name, count):
        self.stack.get_page(self.stack.get_child_by_name(name)).set_badge_number(count)
        label = self.side_rows[name].count
        label.set_label(str(count) if count < 100 else "99+")
        label.set_visible(count > 0)
        self._show_waiting()

    def _show_waiting(self, *_):
        """A loader where a count is still to come from the phone."""
        for name, what in (("recents", "calls"), ("messages", "messages")):
            row, text = self.side_rows[name], self.app.waiting_for(what)
            row.waiting.set_visible(bool(text) and not row.count.get_visible())
            row.set_tooltip_text(text or None)

    def show_message_count(self, count):
        self._show_count("messages", count)
        self.home.update()

    def show_badge(self):
        self._show_count("notifications", len(self.notifications.rows))
        self.home.update()

    def _calls_shown(self):
        return (self.stack.get_visible_child_name() == "recents" and self.is_active()
                and self.split.get_mapped())

    def _calls_opened(self):
        """Not for a call missed while they are open: nobody may be at the computer."""
        if self._calls_shown():
            self.app.clear_missed()
        self.show_missed()

    def show_missed(self):
        """Counts who called in vain since the calls were last looked at."""
        history, config = self.app.book.history, self.app.config
        newest = max((h.when for h in history), default="")
        if self._calls_shown() and newest > config["calls-seen"]:
            self.app.set_option("calls-seen", newest)
        self._show_count("recents", sum(h.when > config["calls-seen"] for h, _n in
                         calls_to_return(history, config["returned"], datetime.now())))

    def show_number(self, number):
        self.stack.set_visible_child_name("keypad")
        self.entry.set_text(number)
        self._focus_page()

    def show_book(self, book):
        self.contacts.splice(0, self.contacts.get_n_items(), contact_items(book))
        self.recents.splice(0, self.recents.get_n_items(), call_items(book))
        self.messages.update()  # it shows the contacts' names
        self.show_missed()
        self.show_reminders()
        self.show_favorites()

    def show_status(self, text, button=""):
        self.banner.set_title(text)
        self.banner.set_button_label(button)
        self.banner.set_revealed(bool(text))

    def show_phone(self, name, calls, notifications, battery=None):
        """notifications is None when they were never set up, and battery when not known."""
        self.phone_name.set_label(name)
        for key, on, text in (
                ("calls", calls, "Calls ready" if calls else "Calls not connected"),
                ("notifications", notifications, "Notifications on" if notifications else
                 "Notifications not set up" if notifications is None
                 else "Notifications offline")):
            dot, label = self.phone_states[key]
            dot.set_css_classes(["dot", "on"] if on else ["dot"])
            label.set_label(text)
        self.battery.set_visible(battery is not None)
        if battery:
            level, charging, exact = battery
            self.battery_icon.set_from_icon_name(
                f"battery-level-{level // 10 * 10}" + (
                    "" if not charging else "-charged" if level == 100 else "-charging")
                + "-symbolic")
            self.battery_label.set_label(battery_text(level, exact, "~").replace("below ", "<"))
            self.battery.set_tooltip_text(f"Phone battery: {battery_text(level, exact)}"
                                          + (", charging" if charging else ""))
            self.battery.set_css_classes(
                ["caption", "error"] if level <= 20 and not charging else ["caption"])

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, use_markup=False))
