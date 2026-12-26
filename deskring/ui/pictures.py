"""The contacts' photos, ready to be drawn."""
from functools import lru_cache

from gi.repository import Gdk, GLib


@lru_cache(maxsize=200)
def _texture(photo):
    try:
        return Gdk.Texture.new_from_bytes(GLib.Bytes.new(photo))
    except GLib.Error:
        return None


def picture(book, name, *numbers):
    """For an Adw.Avatar with this name; None if the contact has no photo."""
    photo = next(filter(None, (book.photo_for(name, n) for n in numbers)), b"")
    return _texture(photo) if photo else None


forget = _texture.cache_clear
