"""The window on Linux, where the system brings WebKitGTK and its Python bindings."""

from __future__ import annotations

import webbrowser
from urllib.parse import urlsplit

from . import Unavailable


def _bindings():
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        for version in ("4.1", "4.0"):
            try:
                gi.require_version("WebKit2", version)
                break
            except ValueError:
                continue
        from gi.repository import GLib, Gtk, WebKit2
    except (ImportError, ValueError) as error:
        raise Unavailable("WebKitGTK is not installed.") from error
    if not Gtk.init_check()[0]:
        raise Unavailable("There is no screen to draw on.")
    return GLib, Gtk, WebKit2


def run(address: str) -> None:
    """Show the app and return once the window is closed."""
    GLib, Gtk, WebKit2 = _bindings()
    GLib.set_prgname("beachmark3d")  # ties the window to the menu entry and its icon
    window = Gtk.Window(title="BeachMark3D")
    window.set_default_size(1360, 860)
    window.set_size_request(960, 620)
    view = WebKit2.WebView()

    def ours(uri: str) -> bool:
        return urlsplit(uri.removeprefix("blob:")).netloc == urlsplit(address).netloc

    def decide(_view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        uri = decision.get_navigation_action().get_request().get_uri()
        if ours(uri):
            return False
        if decision.get_navigation_action().is_user_gesture():
            webbrowser.open(uri)
        decision.ignore()
        return True

    def save_as(download, suggested):
        box = Gtk.FileChooserNative.new("Save as", window, Gtk.FileChooserAction.SAVE)
        box.set_current_name(suggested)
        box.set_do_overwrite_confirmation(True)
        if box.run() == Gtk.ResponseType.ACCEPT:
            download.set_destination(box.get_uri())
        else:
            download.cancel()
        return True

    view.connect("decide-policy", decide)
    view.connect("context-menu", lambda *_: True)
    view.connect("notify::title", lambda *_: window.set_title(view.get_title() or "BeachMark3D"))
    view.get_context().connect(
        "download-started", lambda _c, d: d.connect("decide-destination", save_as)
    )
    window.connect("destroy", Gtk.main_quit)
    # Closing asks the page first, which holds it open while a setup is not saved.
    window.connect("delete-event", lambda *_: view.try_close() or True)
    view.connect("close", lambda *_: window.destroy())
    window.add(view)
    view.load_uri(address)
    window.show_all()
    Gtk.main()
