"""TinTito for Linux: the shared web UI in a GTK 4 + WebKitGTK 6 window.

The page in public/ talks to `window.TinTitoNative` (see public/transport.js).
Here that object is a small injected script that posts messages to Python,
and Python runs the telnet sessions itself (tintito/telnet.py), so no bridge
is needed. Extras for the desktop: a tray icon, start at login (optionally
hidden in the tray), and a "Desktop" theme that follows Omarchy's colours.
"""

import base64
import json
import mimetypes
import os
import shlex
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("WebKit", "6.0")
gi.require_version("Soup", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Soup, WebKit  # noqa: E402

from . import APP_ID, VERSION, autostart, desktop_theme  # noqa: E402
from .telnet import TelnetSession, clean_host  # noqa: E402
from .tray import Tray, pixmaps_from_file  # noqa: E402

SCHEME = "tintito"
START_URL = f"{SCHEME}://app/index.html"
BACKGROUND = "#080d13"
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "font-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'")
MIME = {
  ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
  ".json": "application/json", ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml",
  ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2", ".ttf": "font/ttf",
  ".txt": "text/plain",
}
TILING = ("hyprland", "sway", "niri", "river", "i3", "bspwm", "qtile", "dwl", "wayfire", "labwc")

MENU_SHOW, MENU_AUTOSTART, MENU_HIDDEN, MENU_QUIT = 1, 3, 4, 6


def web_root():
  env = os.environ.get("TINTITO_WEB")
  if env:
    return Path(env)
  return Path(__file__).resolve().parent.parent.parent / "public"


def icon_dirs():
  """Icon theme roots to search: TINTITO_ICONS, the source tree, the system."""
  dirs = []
  if os.environ.get("TINTITO_ICONS"):
    dirs.append(Path(os.environ["TINTITO_ICONS"]))
  dirs.append(Path(__file__).resolve().parent.parent / "icons")
  for base in GLib.get_system_data_dirs():
    dirs.append(Path(base) / "icons")
  return dirs


def tray_icon():
  """(icon theme root, png) for the tray icon, or (None, None)."""
  for root in icon_dirs():
    png = root / "hicolor/64x64/apps" / f"{APP_ID}-tray.png"
    if png.is_file():
      return root, png
  return None, None


def wants_decorations(env=os.environ):
  """No client-side title bar on tiling window managers; they draw their own
  borders and a title bar only wastes space. TINTITO_DECORATIONS=1/0 decides."""
  forced = env.get("TINTITO_DECORATIONS", "").strip().lower()
  if forced in ("1", "yes", "true", "on"):
    return True
  if forced in ("0", "no", "false", "off"):
    return False
  if any(env.get(k) for k in ("HYPRLAND_INSTANCE_SIGNATURE", "SWAYSOCK", "NIRI_SOCKET", "I3SOCK")):
    return False
  desktop = (env.get("XDG_CURRENT_DESKTOP", "") + ":" + env.get("XDG_SESSION_DESKTOP", "")).lower()
  return not any(name in desktop.split(":") for name in TILING)


def launch_command():
  """How autostart should start us: the installed launcher when we have one."""
  cmd = os.environ.get("TINTITO_LAUNCHER")
  if cmd:
    return shlex.quote(cmd)
  return "tintito"


class Bridge:
  """The Python side of TinTitoNative for one web view."""

  def __init__(self, app, view):
    self.app = app
    self.view = view
    self.sessions = {}

  def handle(self, msg):
    op = msg.get("op")
    sid = msg.get("id")
    if op == "connect":
      self.connect(int(sid), msg.get("host"), msg.get("port"), bool(msg.get("tls")),
                   msg.get("cols"), msg.get("rows"), msg.get("charset"))
    elif op == "send":
      self.send(int(sid), msg.get("data"))
    elif op == "close":
      self.close(int(sid))
    elif op == "autostart":
      self.app.set_autostart(bool(msg.get("enabled")), bool(msg.get("hidden")))

  def connect(self, sid, host_in, port, tls, cols, rows, charset):
    self.emit(sid, "open")
    host = clean_host(host_in)
    try:
      port = int(port)
    except (TypeError, ValueError):
      port = 0
    if host is None or not 1 <= port <= 65535:
      self.emit(sid, "text", json.dumps({"type": "status", "state": "error", "message": "Enter a valid host and port."}))
      self.emit(sid, "close", None, 1000, "invalid address")
      return
    utf8 = not charset or str(charset).lower() == "utf-8"
    bridge = self

    class Listener:
      def on_status(self, text):
        GLib.idle_add(bridge._status, sid, host, port, text)

      def on_data(self, data):
        GLib.idle_add(bridge._data, sid, data)

      def on_closed(self):
        GLib.idle_add(bridge._closed, sid)

    session = TelnetSession(host, port, tls, cols, rows, utf8, Listener())
    self.sessions[sid] = (session, f"{host}:{port}")
    session.start()

  def _status(self, sid, host, port, text):
    self.emit(sid, "text", text)
    try:
      state = json.loads(text).get("state")
    except ValueError:
      state = None
    if state == "connected":
      self.app.set_status(f"Connected to {host}:{port}")
    elif state in ("closed", "error"):
      self.app.set_status("")
    return False

  def _data(self, sid, data):
    self.emit(sid, "data", base64.b64encode(data).decode("ascii"))
    return False

  def _closed(self, sid):
    if self.sessions.pop(sid, None) is not None:
      self.emit(sid, "close", None, 1000, "")
    if not self.sessions:
      self.app.set_status("")
    return False

  def send(self, sid, text):
    entry = self.sessions.get(sid)
    if entry is None or not isinstance(text, str) or len(text) > 16 * 1024:
      return
    session = entry[0]
    try:
      msg = json.loads(text)
    except ValueError:
      return
    kind = msg.get("type")
    if kind == "input" and "b64" in msg:
      try:
        session.input_bytes(base64.b64decode(str(msg["b64"])))
      except ValueError:
        pass
    elif kind == "input":
      session.input(str(msg.get("data", "")))
    elif kind == "raw":
      session.raw(str(msg.get("data", "")))
    elif kind == "resize":
      session.resize(msg.get("cols", 80), msg.get("rows", 24))
    elif kind == "ping":
      self.emit(sid, "text", json.dumps({"type": "pong", "ts": int(GLib.get_real_time() / 1000)}))

  def close(self, sid):
    entry = self.sessions.pop(sid, None)
    if entry:
      entry[0].close()
    if not self.sessions:
      self.app.set_status("")

  def close_all(self):
    for session, _label in list(self.sessions.values()):
      session.close()
    self.sessions.clear()

  def emit(self, sid, kind, payload=None, code=0, reason=None):
    script = "window.__tintitoNative&&window.__tintitoNative.emit({},{},{},{},{})".format(
      int(sid), json.dumps(kind), json.dumps(payload), int(code), json.dumps(reason))
    self.app.run_js(script)


class TinTito(Gtk.Application):
  def __init__(self):
    super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
    self.add_main_option("hidden", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                         "Start hidden in the tray (shows the window if there is no tray)", None)
    self.add_main_option("version", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                         "Print the version and exit", None)
    self.window = None
    self.view = None
    self.bridge = None
    self.tray = None
    self.status = ""
    self.start_hidden = False
    self.theme = None
    self.theme_monitors = []
    self.theme_timer = 0
    self.held = False

  # ------------------------------------------------------------ startup

  def do_handle_local_options(self, options):
    if options.contains("version"):
      print(f"TinTito {VERSION}")
      return 0
    self.start_hidden = options.contains("hidden")
    return -1

  def do_startup(self):
    Gtk.Application.do_startup(self)
    GLib.set_application_name("TinTito")
    Gtk.Window.set_default_icon_name(APP_ID)
    display = Gdk.Display.get_default()
    if display:
      # Find the icon when running from the source tree, too.
      Gtk.IconTheme.get_for_display(display).add_search_path(str(Path(__file__).resolve().parent.parent / "icons"))

    quit_action = Gio.SimpleAction.new("quit", None)
    quit_action.connect("activate", lambda *_: self.quit_app())
    self.add_action(quit_action)
    self.set_accels_for_action("app.quit", ["<Control>q"])

    self.theme = desktop_theme.current_theme()
    self.watch_theme()

    root, png = tray_icon()
    self.tray = Tray(APP_ID, "TinTito", f"{APP_ID}-tray", pixmaps_from_file(png) if png else [],
                     str(root) if root else "", self.menu_items, self.toggle_window, self.menu_clicked,
                     self.tray_changed)
    self.tray.start()

  def do_activate(self):
    if self.window is None:
      self.build_window()
      if self.start_hidden:
        # The tray registers asynchronously; show the window if none appears.
        self.hold_app(True)
        GLib.timeout_add(2500, self._show_if_no_tray)
        return
    self.show_window()

  def _show_if_no_tray(self):
    if not (self.tray and self.tray.available):
      self.show_window()
    return False

  def build_window(self):
    win = Gtk.ApplicationWindow(application=self, title="TinTito")
    win.set_default_size(1100, 720)
    win.set_icon_name(APP_ID)
    win.set_decorated(wants_decorations())
    win.connect("close-request", self.on_close_request)

    context = WebKit.WebContext()
    context.register_uri_scheme(SCHEME, self.serve)
    security = context.get_security_manager()
    security.register_uri_scheme_as_secure(SCHEME)
    security.register_uri_scheme_as_cors_enabled(SCHEME)

    data = Path(GLib.get_user_data_dir()) / "tintito" / "webkit"
    cache = Path(GLib.get_user_cache_dir()) / "tintito" / "webkit"
    session = WebKit.NetworkSession.new(str(data), str(cache))

    manager = WebKit.UserContentManager()
    manager.register_script_message_handler("tintito", None)
    manager.connect("script-message-received::tintito", self.on_message)
    self.content_manager = manager

    view = WebKit.WebView(web_context=context, network_session=session, user_content_manager=manager)
    settings = view.get_settings()
    settings.set_enable_developer_extras(os.environ.get("TINTITO_DEBUG") == "1")
    settings.set_enable_back_forward_navigation_gestures(False)
    settings.set_media_playback_requires_user_gesture(False)  # the bell
    settings.set_enable_html5_database(False)
    rgba = Gdk.RGBA()
    rgba.parse(self.theme["vars"]["--bg"] if self.theme else BACKGROUND)
    view.set_background_color(rgba)
    view.connect("decide-policy", self.on_policy)
    view.connect("context-menu", self.on_context_menu)

    self.view = view
    self.bridge = Bridge(self, view)
    self.inject()
    win.set_child(view)
    self.window = win
    view.load_uri(START_URL)

  # ------------------------------------------------------------ the page

  def desktop_state(self):
    enabled, hidden = autostart.read()
    return {
      "theme": self.theme,
      "autostart": {"enabled": enabled, "hidden": hidden},
      "tray": bool(self.tray and self.tray.available),
    }

  def inject(self):
    state = json.dumps(self.desktop_state())
    script = """
(() => {
  const post = (msg) => window.webkit.messageHandlers.tintito.postMessage(JSON.stringify(msg));
  const desktop = Object.assign(%s, {
    setAutostart(enabled, hidden) { post({ op: 'autostart', enabled: !!enabled, hidden: !!hidden }); },
  });
  window.TinTitoNative = Object.freeze({
    platform: () => 'linux',
    connect: (id, host, port, tls, cols, rows, charset) =>
      post({ op: 'connect', id, host, port, tls, cols, rows, charset }),
    send: (id, data) => post({ op: 'send', id, data }),
    close: (id) => post({ op: 'close', id }),
    desktop,
  });
  window.__tintitoDesktopUpdate = (next) => {
    Object.assign(desktop, next);
    window.dispatchEvent(new Event('tintito-desktop'));
  };
})();
""" % state
    self.content_manager.remove_all_scripts()
    self.content_manager.add_script(WebKit.UserScript.new(
      script, WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, None, None))

  def push_desktop(self):
    """Tell the open page that the theme, autostart, or tray changed."""
    if not self.view:
      return
    self.inject()  # so a reload starts with the same state
    self.run_js("window.__tintitoDesktopUpdate&&window.__tintitoDesktopUpdate(%s)" % json.dumps(self.desktop_state()))

  def run_js(self, script):
    if self.view:
      self.view.evaluate_javascript(script, -1, None, None, None, None, None)

  def on_message(self, manager, value):
    try:
      msg = json.loads(value.to_string())
    except (ValueError, TypeError):
      return
    if isinstance(msg, dict) and self.bridge:
      try:
        self.bridge.handle(msg)
      except (TypeError, ValueError):
        pass

  def serve(self, request):
    root = web_root().resolve()
    path = request.get_path() or "/"
    if path in ("", "/"):
      path = "/index.html"
    target = (root / path.lstrip("/")).resolve()
    if root not in target.parents or not target.is_file():
      request.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "Not found", Gio.IOErrorEnum.NOT_FOUND))
      return
    data = target.read_bytes()
    stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
    response = WebKit.URISchemeResponse.new(stream, len(data))
    mime = MIME.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    response.set_content_type(mime)
    headers = Soup.MessageHeaders.new(Soup.MessageHeadersType.RESPONSE)
    headers.append("Content-Security-Policy", CSP)
    headers.append("Cache-Control", "no-store")
    response.set_http_headers(headers)
    request.finish_with_response(response)

  def on_policy(self, view, decision, kind):
    if kind not in (WebKit.PolicyDecisionType.NAVIGATION_ACTION, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION):
      return False
    uri = decision.get_navigation_action().get_request().get_uri()
    if uri.startswith(f"{SCHEME}://app/") and kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
      return False
    decision.ignore()
    if uri.startswith(("http://", "https://", "mailto:")):
      Gtk.UriLauncher.new(uri).launch(self.window, None, None, None)
    return True

  def on_context_menu(self, view, menu, hit):
    # Keep copy/paste; drop page navigation items that make no sense here.
    drop = {WebKit.ContextMenuAction.GO_BACK, WebKit.ContextMenuAction.GO_FORWARD,
            WebKit.ContextMenuAction.STOP, WebKit.ContextMenuAction.RELOAD}
    for item in list(menu.get_items()):
      if item.get_stock_action() in drop:
        menu.remove(item)
    return menu.get_n_items() == 0

  # ------------------------------------------------------------ window and tray

  def show_window(self):
    if self.window is None:
      self.build_window()
    self.window.present()
    self.hold_app(False)
    self.tray and self.tray.refresh_menu()

  def hide_window(self):
    if self.window:
      self.hold_app(True)
      self.window.set_visible(False)
      self.tray and self.tray.refresh_menu()

  def toggle_window(self):
    if self.window and self.window.get_visible() and self.window.is_active():
      self.hide_window()
    else:
      self.show_window()

  def hold_app(self, hold):
    if hold and not self.held:
      self.hold()
      self.held = True
    elif not hold and self.held:
      self.release()
      self.held = False

  def on_close_request(self, win):
    if self.tray and self.tray.available:
      self.hide_window()
      return True
    self.quit_app()
    return True

  def quit_app(self):
    if self.bridge:
      self.bridge.close_all()
    if self.tray:
      self.tray.stop()
    self.hold_app(False)
    self.quit()

  def menu_items(self):
    visible = bool(self.window and self.window.get_visible())
    enabled, hidden = autostart.read()
    items = [{"id": MENU_SHOW, "label": "Hide TinTito" if visible else "Show TinTito"}]
    items.append({"separator": True})
    items.append({"id": MENU_AUTOSTART, "label": "Start when I log in", "toggle": enabled})
    items.append({"id": MENU_HIDDEN, "label": "Start hidden in the tray", "toggle": hidden, "enabled": enabled})
    items.append({"separator": True})
    items.append({"id": MENU_QUIT, "label": "Quit TinTito"})
    return items

  def menu_clicked(self, item_id):
    enabled, hidden = autostart.read()
    if item_id == MENU_SHOW:
      if self.window and self.window.get_visible():
        self.hide_window()
      else:
        self.show_window()
    elif item_id == MENU_AUTOSTART:
      self.set_autostart(not enabled, hidden)
    elif item_id == MENU_HIDDEN and enabled:
      self.set_autostart(True, not hidden)
    elif item_id == MENU_QUIT:
      self.quit_app()

  def tray_changed(self, available):
    self.push_desktop()
    if not available and self.window and not self.window.get_visible() and self.held:
      self.show_window()  # never leave a hidden window with no way back

  def set_autostart(self, enabled, hidden):
    try:
      autostart.write(enabled, hidden, launch_command())
    except OSError as e:
      print(f"tintito: could not change autostart: {e}", file=sys.stderr)
    self.push_desktop()
    self.tray and self.tray.refresh_menu()

  def set_status(self, text):
    self.status = text
    if self.window:
      self.window.set_title(f"TinTito · {text.removeprefix('Connected to ')}" if text else "TinTito")
    if self.tray:
      self.tray.set_tooltip(text or "Not connected")

  # ------------------------------------------------------------ desktop theme

  def watch_theme(self):
    for monitor in self.theme_monitors:
      monitor.cancel()
    self.theme_monitors = []
    for path in desktop_theme.watch_paths():
      if not path.is_dir():
        continue
      try:
        monitor = Gio.File.new_for_path(str(path)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
      except GLib.Error:
        continue
      monitor.connect("changed", self.on_theme_files_changed)
      self.theme_monitors.append(monitor)

  def on_theme_files_changed(self, *_):
    if self.theme_timer:
      GLib.source_remove(self.theme_timer)
    self.theme_timer = GLib.timeout_add(300, self.reload_theme)

  def reload_theme(self):
    self.theme_timer = 0
    self.watch_theme()  # the theme directory may have been replaced
    theme = desktop_theme.current_theme()
    if theme != self.theme:
      self.theme = theme
      if self.view and theme:
        rgba = Gdk.RGBA()
        rgba.parse(theme["vars"]["--bg"])
        self.view.set_background_color(rgba)
      self.push_desktop()
    return False


def main(argv=None):
  GLib.set_prgname(APP_ID)  # the X11 WM_CLASS; Wayland gets the app id
  app = TinTito()
  return app.run(sys.argv if argv is None else argv)


if __name__ == "__main__":
  sys.exit(main())
