"""Main window: recent calls, contacts, the keypad and notifications."""
from datetime import date, datetime, timedelta

from gi.repository import Adw, Gio, GLib, GObject, Gtk

from .callwindow import keypad
from .contacts import clean_number, digits
from .lockpage import LockPage
from .notifications import NotificationsPage

DIRECTIONS = {"missed": ("call-missed-symbolic", "Missed"),
              "received": ("call-incoming-symbolic", "Incoming"),
              "dialed": ("call-outgoing-symbolic", "Outgoing")}
NARROW = 620


def day_text(when, today):
    if when == today:
        return "Today"
    if when == today - timedelta(days=1):
        return "Yesterday"
    if today - timedelta(days=7) < when < today:
        return f"{when:%A}"
    return f"{when.day} {when:%B}" + (f" {when.year}" if when.year != today.year else "")


class Item(GObject.Object):
    """A row: a person, or one or more calls with the same person."""
    def __init__(self, title, subtitle, numbers, section, order, icon="", missed=False,
                 trailing="", initials=True, count=1):
        super().__init__()
        self.name, self.subtitle, self.section = title, subtitle, section
        self.title = f"{title} ({count})" if count > 1 else title
        self.numbers = numbers  # [(number, kind)]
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
        key = (when and when.date(), digits(h.number)[-8:], h.direction == "missed")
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
            f"{when:%H:%M}" if when else "", bool(name), len(calls)))
    return items


def contact_items(book):
    people = {}
    for c in book.contacts:
        people.setdefault(c.name, []).append((c.number, c.kind))
    items, letters = [], {}
    for order, (name, numbers) in enumerate(people.items()):
        # The same number is often stored twice, written differently.
        numbers = list({digits(n)[-8:]: (n, k) for n, k in reversed(numbers)}.values())[::-1]
        letter = name[:1].upper() if name[:1].isalpha() else "#"
        number, kind = numbers[0]
        subtitle = (f"{len(numbers)} numbers" if len(numbers) > 1
                    else " · ".join(filter(None, (kind, number))))
        items.append(Item(name, subtitle, numbers,
                          (letters.setdefault(letter, len(letters)), letter), order))
    return items


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="PhoneDesk", default_width=860,
                         default_height=640, width_request=360, height_request=480,
                         hide_on_close=True)
        self.app = app
        self.stack = Adw.ViewStack(vexpand=True)
        self.notifications = NotificationsPage(app)
        for name, title, icon, page in (
                ("recents", "Recent", "document-open-recent-symbolic", self._recents_page()),
                ("contacts", "Contacts", "system-users-symbolic", self._contacts_page()),
                ("keypad", "Keypad", "input-dialpad-symbolic", self._keypad_page()),
                ("notifications", "Notifications", "preferences-system-notifications-symbolic",
                 self.notifications)):
            tab = self.stack.add_titled_with_icon(page, name, title, icon)
        self.notifications_tab = tab

        self.split = Adw.OverlaySplitView(
            sidebar=self._sidebar(), content=self._content(), min_sidebar_width=220,
            max_sidebar_width=240, sidebar_width_fraction=0.28)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {NARROW}sp"))
        for target, name, value in ((self.split, "collapsed", True),
                                    (self.split, "show-sidebar", False),
                                    (self.switcher, "reveal", True),
                                    (self.narrow_menu, "visible", True)):
            narrow.add_setter(target, name, value)
        self.add_breakpoint(narrow)

        self.lock_page = LockPage(app.passcode, app.unlock)
        self.pages = Gtk.Stack()  # no fade: locking must hide everything at once
        self.pages.add_named(self.split, "app")
        self.pages.add_named(self.lock_page, "locked")
        self.toasts = Adw.ToastOverlay(child=self.pages)
        self.set_content(self.toasts)
        self.connect("close-request", lambda *_: app.lock() and False)
        activity = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        activity.connect("event", lambda *_: app.touch() and False)
        self.add_controller(activity)
        self.stack.connect("notify::visible-child-name", self._page_changed)
        self._page_changed()

    # Frame

    def _menu_button(self, **options):
        menu = Gio.Menu()
        menu.append("Refresh from phone", "app.sync")
        menu.append("Preferences", "app.preferences")
        end = Gio.Menu()
        end.append("Lock now", "app.lock")
        end.append("Quit and stop call alerts", "app.quit")
        menu.append_section(None, end)
        return Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                              tooltip_text="Menu", **options)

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
            self.side.append(row)
            self.side_rows[row.name] = row
        self.side.connect("row-selected", lambda _l, row: row and
                          self.stack.set_visible_child_name(row.name))
        # A click, unlike the arrow keys, leaves the sidebar for the page.
        self.side.connect("row-activated", lambda *_: self._focus_page())

        self.phone_name = Gtk.Label(xalign=0, ellipsize=3, css_classes=["heading"])
        lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        lines.append(self.phone_name)
        self.phone_states = {}
        for key in ("calls", "notifications"):
            line = Gtk.Box(spacing=8)
            dot = Gtk.Box(css_classes=["dot"], valign=Gtk.Align.CENTER)
            label = Gtk.Label(xalign=0, ellipsize=3, css_classes=["caption"])
            line.append(dot)
            line.append(label)
            lines.append(line)
            self.phone_states[key] = (dot, label)
        card = Gtk.Box(spacing=12, css_classes=["phone-card"])
        card.append(Gtk.Image(icon_name="phone-symbolic", pixel_size=24,
                              valign=Gtk.Align.START, margin_top=2))
        card.append(lines)

        view = Adw.ToolbarView(content=self.side)
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title="PhoneDesk"))
        header.pack_end(self._menu_button(primary=True))
        view.add_top_bar(header)
        view.add_bottom_bar(card)
        return view

    def _content(self):
        self.page_title = Adw.WindowTitle()
        header = Adw.HeaderBar(title_widget=self.page_title)
        self.narrow_menu = self._menu_button(visible=False)
        header.pack_end(self.narrow_menu)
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
        self.side.select_row(self.side_rows[name])
        if not self.side.get_focus_child():  # arrow keys are moving through the sidebar
            self._focus_page()

    def _focus_page(self):
        def focus():
            if self.stack.get_visible_child_name() == "keypad" and not self.app.locked:
                self.entry.grab_focus_without_selecting()
                self.entry.set_position(-1)
            return GLib.SOURCE_REMOVE
        GLib.idle_add(focus)  # after the clicked row or tab has taken the focus

    def set_locked(self, locked):
        if locked:
            for dialog in list(self.get_dialogs()):
                dialog.force_close()
            self.entry.set_text("")
            self.query.set_text("")
            self.pages.set_visible_child_name("locked")
            self.lock_page.reset()
        else:
            self.pages.set_visible_child_name("app")
            self._page_changed()

    # Lists

    def _recents_page(self):
        self.only_missed = Gtk.CustomFilter.new(
            lambda item: item.missed or self.filter.get_active_name() != "missed")
        self.filter = Adw.ToggleGroup(css_classes=["round"], halign=Gtk.Align.CENTER,
                                      margin_top=6, margin_bottom=6)
        for name, label in (("all", "All"), ("missed", "Missed")):
            self.filter.add(Adw.Toggle(name=name, label=label))
        self.filter.set_active_name("all")
        self.filter.connect("notify::active-name", lambda *_: self.only_missed.changed(
            Gtk.FilterChange.DIFFERENT))
        self.recents, page = self._list_page(
            self.filter, self.only_missed, "document-open-recent-symbolic", "No calls to show",
            "Your phone's calls appear here when it is connected")
        return page

    def _contacts_page(self):
        self.query = Gtk.SearchEntry(placeholder_text="Search name or number")

        def matches(item):
            text = self.query.get_text().strip().casefold()
            number = digits(text)
            return text in item.search or bool(number and any(number in d for d in item.digits))
        wanted = Gtk.CustomFilter.new(matches)
        self.query.connect("search-changed",
                           lambda *_: wanted.changed(Gtk.FilterChange.DIFFERENT))
        search = Adw.Clamp(child=self.query, maximum_size=420, margin_top=6, margin_bottom=6,
                           margin_start=16, margin_end=16)
        self.contacts, page = self._list_page(
            search, wanted, "system-users-symbolic", "No contacts to show",
            "Your phone's contacts appear here when it is connected")
        return page

    def _list_page(self, top, wanted, icon, empty_title, empty_text):
        store = Gio.ListStore(item_type=Item)

        def compare(key):
            return Gtk.CustomSorter.new(lambda a, b, _d: (key(a) > key(b)) - (key(a) < key(b)))
        model = Gtk.FilterListModel(filter=wanted, model=Gtk.SortListModel(
            model=store, sorter=compare(lambda i: i.order),
            section_sorter=compare(lambda i: i.section[0])))
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._row_setup)
        factory.connect("bind", self._row_bind)
        headers = Gtk.SignalListItemFactory()
        headers.connect("setup", lambda _f, h: h.set_child(Gtk.Label(xalign=0)))
        headers.connect("bind", lambda _f, h: h.get_child().set_label(h.get_item().section[1]))
        rows = Gtk.ListView(model=Gtk.NoSelection(model=model), factory=factory,
                            header_factory=headers, css_classes=["people"])
        pages = Gtk.Stack(vexpand=True)
        scroller = Gtk.ScrolledWindow(child=Adw.ClampScrollable(child=rows, maximum_size=760),
                                      hscrollbar_policy=Gtk.PolicyType.NEVER)
        pages.add_named(scroller, "list")
        pages.add_named(Adw.StatusPage(icon_name=icon, title=empty_title,
                                       description=empty_text, css_classes=["compact"]), "empty")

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
            pages.set_visible_child_name("list" if model.get_n_items() else "empty")
            rows.add_tick_callback(show_top)
        model.connect("items-changed", update)
        update()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(top)
        box.append(pages)
        return store, box

    def _row_setup(self, _factory, cell):
        row = Gtk.Box(spacing=14, margin_top=5, margin_bottom=5)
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
        row.call.connect("clicked", lambda button: self._call_clicked(button, cell.get_item()))
        for child in (row.avatar, text, row.trailing, row.call):
            row.append(child)
        cell.set_child(row)
        cell.set_activatable(False)

    def _row_bind(self, _factory, cell):
        row, item = cell.get_child(), cell.get_item()
        row.avatar.set_text(item.name)
        row.avatar.set_show_initials(item.initials)
        row.icon.set_from_icon_name(item.icon)
        row.icon.set_visible(bool(item.icon))
        row.icon.set_css_classes(["missed"] if item.missed else ["dim-label"])
        row.title.set_label(item.title)
        row.title.set_css_classes(["heading", *(["missed"] if item.missed else [])])
        row.subtitle.set_label(item.subtitle)
        row.trailing.set_label(item.trailing)
        row.call.set_tooltip_text(f"Call {item.name}")
        row.call.set_sensitive(bool(item.numbers))

    def _call_clicked(self, button, item):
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

        def press(key):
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

    def show_badge(self):
        count = len(self.notifications.rows)
        self.notifications_tab.set_badge_number(count)
        label = self.side_rows["notifications"].count
        label.set_label(str(count))
        label.set_visible(count > 0)

    def show_number(self, number):
        self.stack.set_visible_child_name("keypad")
        self.entry.set_text(number)
        self._focus_page()

    def show_book(self, book):
        self.contacts.splice(0, self.contacts.get_n_items(), contact_items(book))
        self.recents.splice(0, self.recents.get_n_items(), call_items(book))

    def show_status(self, text, button=""):
        self.banner.set_title(text)
        self.banner.set_button_label(button)
        self.banner.set_revealed(bool(text))

    def show_phone(self, name, calls, notifications):
        """notifications is None when they were never set up."""
        self.phone_name.set_label(name)
        for key, on, text in (
                ("calls", calls, "Calls ready" if calls else "Calls not connected"),
                ("notifications", notifications, "Notifications on" if notifications else
                 "Notifications not set up" if notifications is None
                 else "Notifications offline")):
            dot, label = self.phone_states[key]
            dot.set_css_classes(["dot", "on"] if on else ["dot"])
            label.set_label(text)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, use_markup=False))
