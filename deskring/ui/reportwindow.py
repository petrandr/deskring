"""Shows a problem report before it is saved, so that it is clear what is in it."""
import threading

from gi.repository import Adw, Gio, GLib, Gtk

from .compat import spinner
from ..report import about, compose, logs, private_words


class ReportDialog(Adw.Dialog):
    def __init__(self, app, folder):
        super().__init__(title="Problem report", content_width=680, content_height=620)
        self.app, self.text = app, ""
        self.save = Gtk.Button(label="Save…", sensitive=False,
                               css_classes=["suggested-action"])
        self.save.connect("clicked", self._choose)
        header = Adw.HeaderBar()
        header.pack_start(self.save)
        intro = Gtk.Label(
            label="This is everything the report contains. It has no names, phone numbers or "
            "messages. Save it and send it to whoever is helping you: Deskring sends nothing "
            "by itself.", wrap=True, xalign=0, margin_top=6, margin_bottom=12, margin_start=18,
            margin_end=18)
        self.view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                 wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=12,
                                 bottom_margin=12, left_margin=18, right_margin=18)
        self.view.update_property([Gtk.AccessibleProperty.LABEL], ["Report"])
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                                     width_request=32, height_request=32), "loading")
        self.stack.add_named(Gtk.ScrolledWindow(child=self.view), "report")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(intro)
        box.append(self.stack)
        self.toasts = Adw.ToastOverlay(child=box)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(header)
        self.set_child(view)

        words = private_words() + [w for p in app.phones.paired for w in (p.name, *p.name.split())
                                   if w.lower() not in ("phone", "iphone", "android")]
        testing = app.testing

        def gather():
            computer = about(folder, words)
            log = "Not read in test mode" if testing else logs(words)
            GLib.idle_add(self._show, computer, log, words)
        threading.Thread(target=gather, daemon=True).start()

    def _show(self, computer, log, words):
        self.text = compose(computer, self.app.report.calls, log, words)
        self.view.get_buffer().set_text(self.text)
        self.stack.set_visible_child_name("report")
        self.save.set_sensitive(True)
        return GLib.SOURCE_REMOVE

    def _choose(self, *_):
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        dialog = Gtk.FileDialog(
            title="Save problem report", initial_name="deskring-report.txt",
            initial_folder=Gio.File.new_for_path(folder) if folder else None)

        def chosen(dialog, result):
            try:
                file = dialog.save_finish(result)
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self._tell(f"Could not save: {error.message}")
                return
            self.write(file)
        dialog.save(self.app.window, None, chosen)

    def write(self, file):
        try:
            file.replace_contents(self.text.encode(), None, False,
                                  Gio.FileCreateFlags.REPLACE_DESTINATION
                                  | Gio.FileCreateFlags.PRIVATE, None)
        except GLib.Error as error:
            return self._tell(f"Could not save: {error.message}")
        self._tell(f"Saved as {file.get_basename()}")

    def _tell(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, use_markup=False))
