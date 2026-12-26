"""Reminders to call someone back. Each is kept under the person's number:
{"number", "name", "missed", "set", "at"}, with times as local ISO text."""
from datetime import datetime, timedelta

from gi.repository import GLib, Gtk

from .phone.contacts import number_key
from .words import day_text

SOON = 30  # minutes, for the button on an alert
MORNING = 9


def choices(now):
    """[(label, time)]"""
    morning = (now + timedelta(days=1)).replace(hour=MORNING, minute=0, second=0, microsecond=0)
    return [(label, now + timedelta(minutes=minutes)) for label, minutes in (
        ("In 10 minutes", 10), ("In 30 minutes", 30), ("In 1 hour", 60), ("In 3 hours", 180))
    ] + [(f"Tomorrow at {MORNING}:00", morning)]


def due(reminders, now):
    """The keys of those whose time has come, also while Deskring was not running."""
    return [key for key, r in reminders.items() if r["at"] <= now.isoformat()]


def settled(reminders, history):
    """The keys of those with a call to or from the person since the reminder was set."""
    return {number_key(h.number) for h in history if h.direction != "missed" and h.when > (
        reminders.get(number_key(h.number)) or {"set": "9999"})["set"]}


def time_text(at, now):
    at = datetime.fromisoformat(at)
    return f"{at:%H:%M}" if at.date() == now.date() else (
        f"{day_text(at.date(), now.date())}, {at:%H:%M}" if at < now else
        f"tomorrow at {at:%H:%M}" if at.date() == now.date() + timedelta(days=1)
        else f"{at.day} {at:%b}, {at:%H:%M}")


def reminder_menu(app, button, number, name, missed):
    """Opens the choices at a button."""
    now, reminder = datetime.now(), app.reminder(number)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    popover = Gtk.Popover(child=box, css_classes=["menu"])
    box.append(Gtk.Label(
        label=f"Reminder: {time_text(reminder['at'], now)}" if reminder
        else "Remind me to call back", xalign=0, margin_start=12, margin_end=12, margin_top=6,
        margin_bottom=6, css_classes=["heading"]))
    options = [(label, lambda at=at: app.set_reminder(number, name, at, missed))
               for label, at in choices(now)]
    if reminder:
        options.append(("Remove reminder", lambda: app.remove_reminders([number_key(number)])))
    chosen = []
    for label, run in options:
        option = Gtk.Button(css_classes=["flat"], child=Gtk.Label(label=label, xalign=0))

        def clicked(_button, run=run):
            chosen.append(run)
            popover.popdown()
        option.connect("clicked", clicked)
        box.append(option)

    def closed(_popover):
        def finish():  # afterwards, as the change may remove the button itself
            popover.unparent()
            for run in chosen:
                run()
            return GLib.SOURCE_REMOVE
        GLib.idle_add(finish)
    popover.set_parent(button)
    popover.connect("closed", closed)
    popover.popup()
    return popover
