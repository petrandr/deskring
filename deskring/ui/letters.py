"""The strip of letters beside the contacts, to jump to one of them."""
from math import ceil
from unicodedata import combining, normalize

from gi.repository import Graphene, Gtk, Pango

SLOT, SMALLEST = 18, 13  # a letter's height; below the smallest, some letters are left out


def plain(name):
    """Without accents or case, so that Όλγα is found under Ο and Émile under E."""
    return "".join(c for c in normalize("NFD", name.strip().casefold()) if not combining(c))


def letter_of(name):
    first = plain(name)[:1]
    return first.upper()[:1] if first.isalpha() else "#"


class LetterStrip(Gtk.Widget):
    """Calls chosen(position) with the first row of the letter under the pointer."""
    def __init__(self, chosen):
        super().__init__(valign=Gtk.Align.CENTER, css_classes=["letters"], visible=False,
                         accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.chosen, self.starts, self.current = chosen, [], 0
        self.bubble = Gtk.Label(css_classes=["letter-bubble"], visible=False, can_target=False,
                                halign=Gtk.Align.END, valign=Gtk.Align.CENTER, margin_end=48)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", lambda _d, _x, y: self._point(y))
        drag.connect("drag-update", lambda d, _x, y: self._point(d.get_start_point()[2] + y))
        for over in ("drag-end", "cancel"):
            drag.connect(over, lambda *_: self.bubble.set_visible(False))
        self.add_controller(drag)

    def set_letters(self, starts):
        """starts: [(letter, position of its first row)]"""
        if starts != self.starts:
            self.starts, self.current = starts, 0
            self.queue_resize()

    def show_position(self, position):
        """Marks the letter of the row at the top."""
        current = max((i for i, (_l, start) in enumerate(self.starts) if start <= position),
                      default=0)
        if current != self.current:
            self.current = current
            self.queue_draw()

    def _point(self, y):
        if self.starts and self.get_height():
            index = int(y * len(self.starts) / self.get_height())
            letter, start = self.starts[min(max(index, 0), len(self.starts) - 1)]
            self.bubble.set_label(letter)
            self.bubble.set_visible(True)
            self.chosen(start)

    def do_measure(self, orientation, _for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 26, 26, -1, -1
        return 0, SLOT * len(self.starts), -1, -1

    def do_snapshot(self, snapshot):
        if not self.starts:
            return
        slot = self.get_height() / len(self.starts)
        every = max(1, ceil(SMALLEST / slot)) if slot else 1
        color = self.get_color()
        faint = color.copy()
        faint.alpha *= 0.55
        for i in range(0, len(self.starts), every):
            here = i == self.current // every * every
            layout = self.create_pango_layout(self.starts[i][0])
            if here:
                bold = self.get_pango_context().get_font_description().copy()
                bold.set_weight(Pango.Weight.HEAVY)
                layout.set_font_description(bold)
            width, height = layout.get_pixel_size()
            snapshot.save()
            snapshot.translate(Graphene.Point().init(
                (self.get_width() - width) / 2, (i + every / 2) * slot - height / 2))
            snapshot.append_layout(layout, color if here else faint)
            snapshot.restore()
