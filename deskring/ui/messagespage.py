"""The Messages page: the conversations, and the one that is open."""
from datetime import date, datetime

from gi.repository import Adw, GLib, Gtk

from ..phone.contacts import clean_number, digits, same_number
from ..phone.messages import can_reply, conversation_key
from .pictures import picture
from .radar import Radar
from ..words import day_text

SHOWN = 100       # messages of a conversation
CONVERSATIONS = 150


def time_text(when, today=None):
    """For the list: the time today, else the day."""
    if not when:
        return ""
    when, today = datetime.fromisoformat(when), today or date.today()
    return (f"{when:%H:%M}" if when.date() == today
            else day_text(when.date(), today) if (today - when.date()).days < 7
            else f"{when.day} {when:%b}" + (f" {when.year}" if when.year != today.year else ""))


def shown_text(message):
    return message.text or ("Picture message" if message.picture else
                            "…" if message.cut else "Empty message")


def arrange(box, widgets, wanted, build):
    """Makes the children of a box those for the keys in wanted, in that order. Those that are
    there stay as they are. widgets is {key: child}; returns the new one."""
    for key in [k for k in widgets if k not in wanted]:
        box.remove(widgets.pop(key))
    found, before = {}, None
    for key in wanted:
        child = found[key] = widgets.get(key) or build(key)
        if key not in widgets:
            box.insert_child_after(child, before)
        elif child.get_prev_sibling() != before:
            box.reorder_child_after(child, before)
        before = child
    return found


class ConversationRow(Gtk.ListBoxRow):
    def __init__(self, conversation, name, photo=None):
        super().__init__(css_classes=["conversation"])
        self.key = conversation.key
        last = conversation.last
        new = bool(conversation.unread)
        row = Gtk.Box(spacing=12)
        row.append(Adw.Avatar(size=40, text=name, show_initials=not name[:1] in "+0123456789",
                              custom_image=photo))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True,
                       valign=Gtk.Align.CENTER)
        top, under = Gtk.Box(spacing=8), Gtk.Box(spacing=8)
        top.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=3,
                             css_classes=["heading"] if new else []))
        top.append(Gtk.Label(label=time_text(last.when), css_classes=[
            "caption", "numeric", "accent" if new else "dim-label"]))
        under.append(Gtk.Label(
            label=("You: " if last.mine else "") + " ".join(shown_text(last)[:200].split()),
            xalign=0, hexpand=True, ellipsize=3,
            css_classes=["caption", *([] if new else ["dim-label"])]))
        if new:
            under.append(Gtk.Box(css_classes=["dot", "new"], valign=Gtk.Align.CENTER))
        text.append(top)
        text.append(under)
        row.append(text)
        self.set_child(row)


class NewMessageDialog(Adw.Dialog):
    """Chooses whom to write to: one of the contacts, or any number."""
    def __init__(self, page, text=""):
        super().__init__(title="New message", content_width=400, content_height=460)
        self.page = page
        self.query = Gtk.SearchEntry(text=text, placeholder_text="Name or number", margin_start=16,
                                     margin_end=16, margin_top=6, margin_bottom=6)
        self.query.connect("search-changed", lambda *_: self._show())
        self.query.connect("activate", lambda *_: self.rows and self._choose(self.rows[0]))
        self.list = Gtk.ListBox(css_classes=["navigation-sidebar"],
                                selection_mode=Gtk.SelectionMode.NONE)
        self.list.connect("row-activated", lambda _l, row: self._choose(row.number))
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(
            child=self.list, hscrollbar_policy=Gtk.PolicyType.NEVER))
        view.add_top_bar(Adw.HeaderBar())
        view.add_top_bar(self.query)
        self.set_child(view)
        self.set_focus(self.query)
        self._show()

    def _show(self):
        text = self.query.get_text().strip()
        number, wanted = clean_number(text), text.casefold()
        found = [(c.name, c.number, c.kind) for c in self.page.app.book.contacts
                 if wanted in c.name.casefold() or number and digits(number) in digits(c.number)]
        if number and can_reply(number) and not any(n == number for _c, n, _k in found):
            found.insert(0, (number, number, "Write to this number"))
        self.list.remove_all()
        self.rows = [number for _name, number, _kind in found[:30]]
        for name, number, kind in found[:30]:
            row = Adw.ActionRow(title=name, use_markup=False, activatable=True,
                                subtitle=kind if name == number else
                                " · ".join(t for t in (kind, number) if t))
            row.number = number
            row.add_prefix(Adw.Avatar(size=32, text=name, show_initials=name != number,
                                      custom_image=picture(self.page.app.book, name, number)))
            self.list.append(row)

    def _choose(self, number):
        self.close()
        self.page.show(conversation_key(number), number)


class MessagesPage(Adw.Bin):
    def __init__(self, app, window):
        super().__init__()
        self.app, self.window = app, window
        self.key = self.address = ""  # of the open conversation
        self.drafts = {}
        self.fresh = set()  # conversations with messages that came while Deskring ran
        self._rows, self._listed = {}, None
        self._drawn = {}  # what is shown of a message: its widget
        self._from_end = None  # where to stay when older messages come in above

        self.query = Gtk.SearchEntry(placeholder_text="Search messages", hexpand=True)
        self.query.connect("search-changed", lambda *_: self._show_list())
        self.write = Gtk.Button(icon_name="document-edit-symbolic", tooltip_text="New message",
                                css_classes=["flat"])
        self.write.connect("clicked", lambda *_: self.write_new())
        top = Gtk.Box(spacing=6, margin_start=10, margin_end=10, margin_top=6, margin_bottom=6)
        top.append(self.query)
        top.append(self.write)
        self.list = Gtk.ListBox(css_classes=["navigation-sidebar", "conversations"])
        self.list.set_placeholder(Gtk.Label(label="Nothing found", margin_top=24,
                                            css_classes=["dim-label"]))
        self.list.connect("row-activated", lambda _l, row: self.show(row.key))
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side.append(top)
        self.unread = Gtk.Label(xalign=0, hexpand=True, css_classes=["caption", "dim-label"])
        self.read_all = Gtk.Button(label="Mark all as read", css_classes=["flat", "see-all"])
        self.read_all.connect("clicked", self._read_all)
        self.unread_line = Gtk.Box(margin_start=16, margin_end=10, margin_bottom=4)
        self.unread_line.append(self.unread)
        self.unread_line.append(self.read_all)
        side.append(self.unread_line)
        side.append(Gtk.ScrolledWindow(child=self.list, vexpand=True,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER))

        self.split = Adw.NavigationSplitView(
            sidebar=Adw.NavigationPage(title="Messages", child=side),
            content=Adw.NavigationPage(title="Conversation", child=self._chat()),
            min_sidebar_width=230, max_sidebar_width=300, sidebar_width_fraction=0.4)
        self.split.connect("notify::collapsed", lambda *_: self._show_back())
        self.split.connect("notify::show-content", self._left)

        self.again = Gtk.Button(halign=Gtk.Align.CENTER,
                                css_classes=["pill", "suggested-action"])
        self.again.connect("clicked", self._again)
        self.empty = Adw.StatusPage(icon_name="mail-unread-symbolic", child=self.again,
                                    css_classes=["compact"])
        busy = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                       valign=Gtk.Align.CENTER)
        busy.append(Radar("mail-unread-symbolic"))
        busy.append(Gtk.Label(label="Loading your messages…", css_classes=["title-2"]))
        busy.append(Gtk.Label(label="Allow message access if the phone asks",
                              css_classes=["dim-label"]))
        self.pages = Gtk.Stack(hhomogeneous=False)
        for name, page in (("split", self.split), ("empty", self.empty), ("busy", busy)):
            self.pages.add_named(page, name)
        self.set_child(self.pages)
        self.connect("map", lambda *_: self.seen())
        self.update()

    def _chat(self):
        self.back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Back",
                               css_classes=["flat", "circular"], visible=False)
        self.back.connect("clicked", lambda *_: self.split.set_show_content(False))
        self.name = Gtk.Label(xalign=0, ellipsize=3, css_classes=["heading"])
        self.number = Gtk.Label(xalign=0, ellipsize=3, css_classes=["caption", "dim-label"])
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                        valign=Gtk.Align.CENTER)
        names.append(self.name)
        names.append(self.number)
        self.call = Gtk.Button(icon_name="call-start-symbolic", tooltip_text="Call",
                               valign=Gtk.Align.CENTER,
                               css_classes=["flat", "circular", "row-call"])
        self.call.connect("clicked", lambda *_: self.app.dial(self.address))
        self.header = Gtk.Box(spacing=10, css_classes=["chat-header"])
        for child in (self.back, names, self.call):
            self.header.append(child)

        self.bubbles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                               valign=Gtk.Align.END, margin_top=12, margin_bottom=8,
                               margin_start=14, margin_end=14)
        self.scroller = Gtk.ScrolledWindow(child=self.bubbles, vexpand=True,
                                           hscrollbar_policy=Gtk.PolicyType.NEVER)
        self._at_end = True
        place = self.scroller.get_vadjustment()

        def resized(*_):
            """This comes while GTK lays the page out, too late for it to move the messages
            there: without a second time, they would only move at the next change."""
            if self._at_end:
                place.set_value(place.get_upper() - place.get_page_size())
            elif self._from_end is not None:
                place.set_value(place.get_upper() - self._from_end)
            else:
                return
            self._from_end = None
            GLib.idle_add(lambda: self.bubbles.get_parent().queue_allocate(),
                          priority=GLib.PRIORITY_HIGH_IDLE)
        place.connect("changed", resized)
        place.connect("value-changed", lambda *_: setattr(
            self, "_at_end",
            place.get_value() + place.get_page_size() >= place.get_upper() - 40))

        self.entry = Gtk.Entry(placeholder_text="Text message", hexpand=True, max_length=1000,
                               show_emoji_icon=True, css_classes=["compose"])
        self.entry.connect("changed", self._typed)
        self.entry.connect("activate", self._send)
        self.send = Gtk.Button(icon_name="go-up-symbolic", tooltip_text="Send",
                               valign=Gtk.Align.CENTER, sensitive=False,
                               css_classes=["circular", "suggested-action"])
        self.send.connect("clicked", self._send)
        self.compose = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=6,
                               margin_bottom=12)
        self.compose.append(self.entry)
        self.compose.append(self.send)
        self.no_reply = Gtk.Label(label="This sender does not take replies", margin_top=8,
                                  margin_bottom=16, css_classes=["caption", "dim-label"])
        chat = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for child in (self.header, self.scroller, self.compose, self.no_reply):
            chat.append(child)
        self.chat = Gtk.Stack(hhomogeneous=False)
        self.chat.add_named(Adw.StatusPage(
            icon_name="mail-unread-symbolic", title="Your messages", css_classes=["compact"],
            description="Choose a conversation"), "none")
        self.chat.add_named(chat, "chat")
        return self.chat

    def write_new(self, text=""):
        NewMessageDialog(self, text).present(self.window)

    # State

    def name_for(self, conversation):
        """The computer's copy of the contacts first: the phone often sends no name."""
        return (self.app.book.name_for(conversation.address) or conversation.name
                or conversation.address)

    @property
    def open_now(self):
        """The key of the conversation the user is looking at, or ""."""
        return self.key if (self.get_mapped() and self.window.is_active() and (
            self.split.get_show_content() or not self.split.get_collapsed())) else ""

    def update(self):
        messages = self.app.messages
        state, self.conversations = messages.state, messages.conversations
        on = self.app.config["messages"]
        self.pages.set_visible_child_name(
            "split" if on and (self.conversations or self.key or state == "ready")
            else "busy" if on and state == "loading" else "empty")
        self.write.set_sensitive(state == "ready")
        failed = state == "failed"
        self.empty.set_title(
            "Messages are turned off" if not on else
            "The phone did not share its messages" if failed else "No messages to show")
        self.empty.set_description(
            "" if not on else
            "In the phone's Bluetooth settings, open this computer and allow message access"
            if failed else "Your phone's text messages appear here when it is connected")
        self.again.set_label("Turn on" if not on else "Try again" if failed
                             else "Connect phone")
        self.again.set_visible(not on or failed or not self.app.phones.paired
                               and not self.app.telephony.gateways)
        self._show_list()
        self._show_chat()
        self._show_badge()

    def _again(self, *_):
        if not self.app.config["messages"]:
            self.app.set_option("messages", True)
        elif self.app.messages.state == "failed":
            self.app.open_messages(again=True)
        else:
            self.app.connect_phone_dialog()

    def _show_badge(self):
        self.fresh &= {c.key for c in self.conversations if c.unread}
        count = sum(len(c.unread) for c in self.conversations)
        self.unread.set_label(f"{count} unread")
        self.unread_line.set_visible(count > 0)
        self.read_all.set_sensitive(self.app.messages.state == "ready")
        self.window.show_message_count(count)

    def _read_all(self, *_):
        for key in self.fresh:
            self.app.withdraw_notification("message" + key)
        self.app.messages.read_all(lambda failed: failed and self.app.tell(
            f"Your phone did not mark {failed} message{'' if failed == 1 else 's'} as read"))

    def forget(self):
        self.key = self.address = ""
        self.drafts, self.fresh = {}, set()
        self.query.set_text("")
        self.entry.set_text("")
        self.split.set_show_content(False)
        self.window.new_message = None  # to write again after unlocking
        for dialog in list(self.window.get_dialogs()):
            if isinstance(dialog, NewMessageDialog):
                dialog.force_close()

    # The list

    def _show_list(self):
        wanted = self.query.get_text().strip().casefold()
        found = [(c, self.name_for(c)) for c in self.conversations]
        if wanted:
            found = [(c, name) for c, name in found
                     if wanted in name.casefold() or wanted in c.address.casefold()
                     or any(wanted in m.text.casefold() for m in c.messages)]
        found = found[:CONVERSATIONS]
        listed = [(c.key, name, c.last, len(c.unread), time_text(c.last.when),
                   picture(self.app.book, name, c.address))
                  for c, name in found]
        if listed != self._listed:
            self._listed = listed
            # Rows that say the same stay, and with them the place in the list.
            rows = dict(zip(listed, found))
            for key in [k for k in self._rows if k not in rows]:
                self.list.remove(self._rows.pop(key))
            for i, (key, (conversation, name)) in enumerate(rows.items()):
                row = self._rows.get(key)
                if row and row.get_index() == i:
                    continue
                if row:
                    self.list.remove(row)
                else:
                    row = self._rows[key] = ConversationRow(conversation, name, key[-1])
                self.list.insert(row, i)
        self._select()

    def _select(self):
        i = 0
        while row := self.list.get_row_at_index(i):
            if row.key == self.key:
                return self.list.select_row(row)
            i += 1
        self.list.select_row(None)

    # The conversation

    def show(self, key, address=""):
        conversation = next((c for c in self.conversations if c.key == key), None)
        self.key = key
        # The number that was chosen, if there is one: what is written goes to it.
        self.address = address if address and not (
            conversation and same_number(address, conversation.address)
        ) else conversation.address if conversation else address
        self._from_end, self._at_end = None, True
        self.entry.set_text(self.drafts.get(key, ""))
        self.entry.set_position(-1)
        self.split.set_show_content(True)
        self.pages.set_visible_child_name("split")
        self._show_chat()
        self._select()
        if self.compose.get_visible():
            self.entry.grab_focus_without_selecting()
            self.entry.set_position(-1)
        self.seen()

    def seen(self):
        """What is on screen counts as read. While in the background, it does not."""
        conversation = next((c for c in self.conversations if c.key == self.key), None)
        if conversation and self.get_mapped():
            self.app.messages.read(conversation, mark=bool(self.open_now))
            if self.open_now:
                self.fresh.discard(self.key)
                self.app.withdraw_notification("message" + self.key)
                self._show_badge()

    def _left(self, *_):
        if not self.split.get_show_content() and self.split.get_collapsed():
            self.key = self.address = ""
            self._show_chat()
            self._select()

    def _show_back(self):
        self.back.set_visible(self.split.get_collapsed())
        if self.split.get_collapsed():
            self.split.set_show_content(bool(self.key))

    def _show_chat(self):
        self.chat.set_visible_child_name("chat" if self.key else "none")
        if not self.key:
            self._drawn = arrange(self.bubbles, self._drawn, [], None)
            return
        conversation = next((c for c in self.conversations if c.key == self.key), None)
        name = (self.name_for(conversation)
                if conversation and same_number(self.address, conversation.address)
                else self.app.book.name_for(self.address) or self.address)
        self.name.set_label(name)
        self.number.set_label(self.address)
        self.number.set_visible(name != self.address)
        reply = can_reply(self.address)
        self.call.set_visible(reply)
        self.compose.set_visible(reply)
        self.no_reply.set_visible(not reply)
        self._typed()
        shown = conversation.messages[-SHOWN:] if conversation else ()
        wanted, day = {}, None
        for message in shown:
            when = datetime.fromisoformat(message.when) if message.when else None
            heading = ""
            if when and when.date() != day:
                day = when.date()
                heading = day_text(day, date.today())
            wanted[message.id, message.text, message.state, heading] = message, when
        place = self.scroller.get_vadjustment()
        if not self._at_end and next(iter(wanted), None) != next(iter(self._drawn), None):
            self._from_end = place.get_upper() - place.get_value()

        def build(key):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            if key[-1]:
                box.append(Gtk.Label(label=key[-1], margin_top=10, margin_bottom=4,
                                     css_classes=["caption", "dim-label"]))
            box.append(self._bubble(*wanted[key]))
            return box
        self._drawn = arrange(self.bubbles, self._drawn, wanted, build)

    @staticmethod
    def _bubble(message, when):
        side = Gtk.Align.END if message.mine else Gtk.Align.START
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, halign=side,
                      margin_start=36 if message.mine else 0,
                      margin_end=0 if message.mine else 36)
        more = "…" if message.cut and message.long else ""
        text = Gtk.Label(label=shown_text(message) + more, wrap=True, wrap_mode=2,
                         xalign=0, selectable=True, can_focus=False,
                         max_width_chars=44, halign=side,
                         css_classes=["bubble", "mine" if message.mine else "theirs"])
        if not message.text:
            text.add_css_class("faint")
        box.append(text)
        box.append(Gtk.Label(
            label="Sending…" if message.state == "sending" else f"{when:%H:%M}" if when else "",
            halign=side, margin_start=6, margin_end=6,
            css_classes=["bubble-time", "numeric", "dim-label"]))
        return box

    def _typed(self, *_):
        text = self.entry.get_text()
        if self.key:
            if text:
                self.drafts[self.key] = text
            else:
                self.drafts.pop(self.key, None)
        ready = self.app.messages.state == "ready"
        self.send.set_sensitive(ready and bool(text.strip()))
        self.entry.set_placeholder_text(
            "Text message" if ready else "Connect your phone to write")

    def _send(self, *_):
        text, key = self.entry.get_text().strip(), self.key
        if not text or not self.send.get_sensitive():
            return

        def failed(error):
            # Back into the box, unless something else is being written by now.
            if not self.drafts.get(key):
                self.drafts[key] = text
                if self.key == key:
                    self.entry.set_text(text)
                    self.entry.set_position(-1)
            self.app.tell(f"The message was not sent: {error}")
        self.entry.set_text("")
        self._at_end = True
        self.app.messages.send(self.address, text, failed)
