"""Deskring with a simulated phone and made-up people. Touches no real phone or settings.
    dbus-run-session -- python3 tools/demo.py
Then type: ring, pickup (they answer your call), hangup (they end it), quit.

Given a folder, it draws the README's screenshots there and ends:
    GDK_SCALE=2 xvfb-run -a -s "-screen 0 2400x1800x24" dbus-run-session -- \\
        python3 tools/demo.py docs/screenshots"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
home = tempfile.TemporaryDirectory()  # never the real settings
os.environ.update(DESKRING_TEST="1", GSETTINGS_BACKEND="memory",
                  XDG_CONFIG_HOME=home.name + "/config", XDG_DATA_HOME=home.name + "/data")
if sys.argv[1:]:
    os.environ.update(GDK_BACKEND="x11", GSK_RENDERER="cairo")

from datetime import datetime, timedelta  # noqa: E402

from deskring.app import App  # noqa: E402
from deskring.phone.contacts import Contact, HistoryEntry  # noqa: E402
from deskring.phone.link import Notification  # noqa: E402
from deskring.phone.messages import Message  # noqa: E402
from fake_phone import FakePhone  # noqa: E402
from gi.repository import Gio, GLib, Graphene, Gsk, Gtk  # noqa: E402

SCALE = 2
NOW = datetime.now()
PEOPLE = {name: f"+1 202 555 01{n}" for name, n in (
    ("Emma Clarke", 12), ("Noah Fischer", 27), ("Olivia Martin", 33), ("Lucas Silva", 48),
    ("Sofia Rossi", 51), ("Daniel Novak", 64), ("Mia Larsen", 76), ("Adam Kowalski", 89))}


def ago(**time):
    return (NOW - timedelta(**time)).isoformat(timespec="seconds")


def fill(app):
    app.config.update(setup=True)
    app.window.show_home()
    show_phone = app.window.show_phone
    app.window.show_phone = lambda *_: show_phone(
        "Android phone", True, True, (76, False, True))
    app._show_status()
    history = [("Noah Fischer", "missed", {"minutes": 18}),
               ("Emma Clarke", "received", {"minutes": 47}),
               ("Sofia Rossi", "dialed", {"hours": 2}),
               ("Mia Larsen", "missed", {"days": 1, "hours": 1}),
               ("Daniel Novak", "received", {"days": 1, "hours": 3}),
               ("Lucas Silva", "dialed", {"days": 2})]
    app.book.set([Contact(name, number) for name, number in sorted(PEOPLE.items())],
                 [HistoryEntry("", PEOPLE[name], way, ago(**when)) for name, way, when in history],
                 [PEOPLE[n] for n in ("Emma Clarke", "Olivia Martin", "Lucas Silva",
                                      "Sofia Rossi", "Adam Kowalski")])
    app.window.show_book(app.book)
    texts = [("Emma Clarke", "Are we still on for lunch tomorrow?", False, {"minutes": 52}),
             ("Emma Clarke", "Yes! 12:30 at the usual place?", True, {"minutes": 50}),
             ("Emma Clarke", "Perfect. I'll book a table for two", False, {"minutes": 49}),
             ("Emma Clarke", "Great, see you there", True, {"minutes": 46}),
             ("Olivia Martin", "The slides look good, thank you!", False, {"hours": 3}),
             ("Adam Kowalski", "Can you call me when you're free?", False, {"minutes": 9}),
             ("Lucas Silva", "Train gets in at 18:40", False, {"days": 1})]
    app.messages.found = {str(i): Message(str(i), PEOPLE[name], name, text, ago(**when), mine,
                                          name != "Adam Kowalski")
                          for i, (name, text, mine, when) in enumerate(texts)}
    app.messages.state = "ready"
    app.messages.emit("changed")
    for i, (title, text, name, minutes) in enumerate((
            ("Team standup", "Starts in 10 minutes", "Calendar", 4),
            ("Your parcel is on its way", "Arriving today between 14:00 and 16:00", "Parcels", 31),
            ("Mia Larsen", "Look at this view!", "Chat", 58))):
        app._notified(None, Notification(
            f"0|app{i}|{i}|x|1", name, title, text, NOW.timestamp() - minutes * 60,
            reply_id="r" if name == "Chat" else "",
            actions=("Mark as read",) if name == "Chat" else ()))


def draw(window, path):
    inside = window.get_content().compute_bounds(window)[1]
    width, height = inside.get_width(), inside.get_height()
    snapshot = Gtk.Snapshot()
    snapshot.scale(SCALE, SCALE)
    clip = Gsk.RoundedRect()
    clip.init_from_rect(Graphene.Rect().init(0, 0, width, height), 12)
    snapshot.push_rounded_clip(clip)
    snapshot.translate(Graphene.Point().init(-inside.get_x(), -inside.get_y()))
    Gtk.WidgetPaintable.new(window).snapshot(snapshot, window.get_width(), window.get_height())
    snapshot.pop()
    renderer = Gsk.CairoRenderer()
    renderer.realize(None)
    renderer.render_texture(snapshot.to_node(), Graphene.Rect().init(
        0, 0, width * SCALE, height * SCALE)).save_to_png(path)
    renderer.unrealize()


def steps(app, phone, folder):
    window, stack = app.window, app.window.stack

    def shot(name, of=window):
        draw(of, os.path.join(folder, name + ".png"))

    def look(name):
        app.config["appearance"] = name
        app._apply_appearance()
    for of in (window, app.call_window):
        of.remove_css_class("solid-csd")  # the frame that windows have on a bare X server
    fill(app)
    for mode in ("light", "dark"):
        look(mode)
        stack.set_visible_child_name("home")
        yield 900
        shot(f"home-{mode}")
    for page in ("recents", "keypad", "messages", "notifications"):
        look("dark" if page in ("keypad", "notifications") else "light")
        stack.set_visible_child_name(page)
        if page == "keypad":
            window.entry.set_text(PEOPLE["Sofia Rossi"])
        if page == "messages":
            window.messages.show(next(c.key for c in app.messages.conversations
                                      if c.address == PEOPLE["Emma Clarke"]))
        yield 1200
        shot("calls" if page == "recents" else page)
    phone.add(PEOPLE["Olivia Martin"], "incoming")
    yield 1500
    shot("incoming", app.call_window)
    app.telephony.answer(app.telephony.calls[0])
    yield 4200
    shot("call", app.call_window)


def main():
    phone = FakePhone(Gio.DBusConnection.new_for_address_sync(
        os.environ["DBUS_SESSION_BUS_ADDRESS"],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None))
    app = App()

    def run(work):
        try:
            GLib.timeout_add(next(work), run, work)
        except StopIteration:
            app.quit()
        return GLib.SOURCE_REMOVE

    def typed(_source, _condition):
        line = sys.stdin.readline()
        said = line.strip()
        call = app.telephony.calls[0] if app.telephony.calls else None
        if said == "ring":
            phone.add(PEOPLE["Olivia Martin"], "incoming")
        elif said == "pickup" and call:
            phone.state(call.path, "active")
        elif said == "hangup" and call:
            phone.remove(call.path)
        elif said == "quit":
            app.quit()
        elif said:
            print("ring, pickup, hangup or quit")
        return bool(line)  # until the input ends
    if sys.argv[1:]:
        os.makedirs(sys.argv[1], exist_ok=True)
        GLib.timeout_add(1500, lambda: run(steps(app, phone, sys.argv[1])))
    else:
        GLib.timeout_add(1500, lambda: fill(app))
        GLib.io_add_watch(sys.stdin, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, typed)
        print(__doc__.split("\n\n")[0].split("\n")[-1])
    app.run([])


if __name__ == "__main__":
    main()
