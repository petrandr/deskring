"""The recorded calls: play and delete them."""
from datetime import date

from gi.repository import Adw, GLib, Gtk

from ..audio.recording import gst
from ..words import day_text


def length_text(seconds):
    hours, rest = divmod(int(seconds), 3600)
    clock = f"{rest // 60}:{rest % 60:02}"
    return f"{hours}:{rest // 60:02}:{rest % 60:02}" if hours else clock


class Player:
    """Plays one file. on_end(error) is called when it is over by itself."""
    def __init__(self, path, on_end, silent=False):
        self.gst = Gst = gst()
        self._on_end = on_end
        self._play = Gst.ElementFactory.make("playbin", None)
        self._play.set_property("uri", GLib.filename_to_uri(path))
        if silent:
            sink = Gst.ElementFactory.make("fakesink", None)
            sink.set_property("sync", True)
            self._play.set_property("audio-sink", sink)
        self._bus = self._play.get_bus()
        self._bus.add_signal_watch()
        self._bus.connect("message::eos", lambda *_: self._over(""))
        self._bus.connect("message::error",
                          lambda _b, m: self._over(m.parse_error()[0].message))
        self.playing = False
        self.toggle()

    def toggle(self):
        self.playing = not self.playing
        self._play.set_state(
            self.gst.State.PLAYING if self.playing else self.gst.State.PAUSED)

    @property
    def position(self):
        known, value = self._play.query_position(self.gst.Format.TIME)
        return value / self.gst.SECOND if known else 0

    def seek(self, seconds):
        self._play.seek_simple(
            self.gst.Format.TIME, self.gst.SeekFlags.FLUSH | self.gst.SeekFlags.ACCURATE,
            int(seconds * self.gst.SECOND))

    def _over(self, error):
        self.stop()
        self._on_end(error)

    def stop(self):
        self._bus.remove_signal_watch()
        self._play.set_state(self.gst.State.NULL)


class RecordingsPage(Gtk.Stack):
    def __init__(self, app):
        super().__init__(vexpand=True)
        self.app = app
        self.player = self.row = None  # what is playing, and its row
        self._timer = 0
        self.list = Gtk.ListBox(css_classes=["people"], valign=Gtk.Align.START,
                                selection_mode=Gtk.SelectionMode.NONE)
        self.add_named(Gtk.ScrolledWindow(
            child=Adw.Clamp(child=self.list, maximum_size=760),
            hscrollbar_policy=Gtk.PolicyType.NEVER), "list")
        turn_on = Gtk.Button(label="Open Preferences", halign=Gtk.Align.CENTER,
                             css_classes=["pill"])
        turn_on.connect("clicked", lambda *_: app.show_preferences())
        for name, title, text, child in (
                ("empty", "No recordings yet", "Press Record in the call window. Tell the other "
                 "person: many countries require it.\n\nRecordings are saved on this computer "
                 "only, without encryption.", None),
                ("off", "Call recording is off", "You can turn it on in Preferences", turn_on)):
            self.add_named(Adw.StatusPage(
                icon_name="audio-input-microphone-symbolic", title=title, description=text,
                child=child, css_classes=["compact"]), name)
        # Another page, a closed window and the lock screen all end the playing.
        self.connect("unmap", lambda *_: self.stop())
        self.update()

    def update(self):
        self.stop()
        self.list.remove_all()
        current = self.app.recorded
        found = [r for r in self.app.recordings.all()
                 if not current or r.path != current.path]
        for recording in found:
            self.list.append(self._row(recording))
        self.set_visible_child_name("list" if found else "empty" if self.app.config["recording"] else "off")

    def _row(self, recording):
        row = Gtk.ListBoxRow(activatable=False, focusable=False)
        row.recording = recording
        row.play = Gtk.Button(valign=Gtk.Align.CENTER, css_classes=["circular", "play"])
        row.play.connect("clicked", lambda *_: self._play_clicked(row))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, spacing=2,
                       valign=Gtk.Align.CENTER)
        text.append(Gtk.Label(label=recording.name, xalign=0, ellipsize=3,
                              css_classes=["heading"]))
        text.append(Gtk.Label(
            label=f"{day_text(recording.when.date(), date.today())}, {recording.when:%H:%M}",
            xalign=0, ellipsize=3, css_classes=["caption", "dim-label"]))
        row.time = Gtk.Label(css_classes=["caption", "dim-label", "numeric"])
        delete = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                            tooltip_text="Delete", css_classes=["flat", "circular"])
        delete.connect("clicked", lambda *_: self._ask_delete(recording))
        line = Gtk.Box(spacing=14, margin_top=5, margin_bottom=5)
        for child in (row.play, text, row.time, delete):
            line.append(child)
        row.bar = Gtk.Scale(visible=False, margin_bottom=4)
        row.bar.set_range(0, max(1, recording.seconds))
        row.bar.update_property([Gtk.AccessibleProperty.LABEL], ["Position"])
        row.bar.connect("change-value", self._moved)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(line)
        box.append(row.bar)
        row.set_child(box)
        self._show(row)
        return row

    def _show(self, row):
        mine = row is self.row
        playing = mine and self.player.playing
        row.play.set_icon_name(f"media-playback-{'pause' if playing else 'start'}-symbolic")
        row.play.set_tooltip_text("Pause" if playing else "Play")
        row.bar.set_visible(mine)
        length = length_text(row.recording.seconds)
        row.time.set_label(f"{length_text(self.player.position)} / {length}" if mine else length)
        row.bar.set_value(self.player.position if mine else 0)

    def _play_clicked(self, row):
        if self.app.telephony.calls:  # the microphone would pass it on
            return self.app.tell("Recordings can be played when the call is over")
        if row is self.row:
            self.player.toggle()
            return self._show(row)
        self.stop()

        def ended(error):
            self.player = None
            self.stop()
            if error:
                self.app.tell(f"Could not play this recording: {error}")
        self.player, self.row = Player(row.recording.path, ended, self.app.testing), row
        self._timer = GLib.timeout_add(250, self._tick)
        self._show(row)

    def _tick(self):
        if self.player.playing:
            self._show(self.row)
        return GLib.SOURCE_CONTINUE

    def _moved(self, _bar, _how, seconds):
        if self.player:
            self.player.seek(max(0, min(seconds, self.row.recording.seconds)))
        return False

    def stop(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self.player:
            self.player.stop()
        row, self.player, self.row = self.row, None, None
        if row:
            self._show(row)

    def _ask_delete(self, recording):
        dialog = Adw.AlertDialog(
            heading="Delete this recording?",
            body=f"The call with {recording.name} will be deleted for good.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _d, answer: answer == "delete"
                       and not self.app.locked and self._delete(recording))
        dialog.present(self.app.window)

    def _delete(self, recording):
        try:
            self.app.recordings.delete(recording)
        except OSError as error:
            self.app.tell(f"Could not delete it: {error.strerror}")
        self.update()
