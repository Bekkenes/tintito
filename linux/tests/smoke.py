"""End-to-end smoke test: start the real app, connect to the demo MUD.

Needs a display (xvfb-run or a Wayland session), a D-Bus session bus, and
the demo world on MUD_PORT (bun tools/demo-mud.js). Writes a screenshot to
SHOT (default artifacts/linux-smoke.png). Exits non-zero on failure.

  dbus-run-session -- xvfb-run -a python3 linux/tests/smoke.py
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
THEME = Path(tempfile.mkdtemp(prefix="tintito-theme-")) / "current/theme"
shutil.copytree(HERE / "fixtures/omarchy/current", THEME.parent)
os.environ["TINTITO_THEME_DIR"] = str(THEME)

from gi.repository import Gio, GLib  # noqa: E402

from tintito import app as tintito_app  # noqa: E402

MUD_PORT = os.environ.get("MUD_PORT", "7777")
SHOT = Path(os.environ.get("SHOT", "artifacts/linux-smoke.png"))
TIMEOUT_S = 40


WATCHER_XML = """
<node><interface name="org.kde.StatusNotifierWatcher">
  <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
</interface></node>
"""


def fake_tray_host():
  """Stand in for Waybar: own org.kde.StatusNotifierWatcher on the bus."""
  bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
  info = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML).interfaces[0]
  bus.register_object("/StatusNotifierWatcher", info,
                      lambda c, s, p, i, m, params, inv: inv.return_value(None), None, None)
  Gio.bus_own_name_on_connection(bus, "org.kde.StatusNotifierWatcher", Gio.BusNameOwnerFlags.NONE, None, None)


class Smoke:
  def __init__(self):
    self.app = tintito_app.TinTito()
    self.app.connect("activate", lambda *_: GLib.idle_add(self.attach))
    self.step = "load"
    self.failures = []
    self.result = 1

  def attach(self):
    view = self.app.view
    view.get_settings().set_enable_write_console_messages_to_stdout(True)
    view.connect("load-changed", self.on_load)
    view.connect("load-failed", lambda v, e, uri, err: self.fail(f"load failed: {uri}: {err.message}"))
    view.connect("web-process-terminated", lambda v, reason: self.fail(f"web process died: {reason}"))
    GLib.timeout_add_seconds(TIMEOUT_S, self.timeout)
    return False

  def js(self, script, then):
    def done(view, res, *_):
      try:
        value = view.evaluate_javascript_finish(res)
        then(json.loads(value.to_json(0) or "null"))
      except GLib.Error as e:
        self.fail(f"{self.step}: {e.message}")
    self.app.view.evaluate_javascript(script, -1, None, None, None, done, None)

  def on_load(self, view, event):
    from gi.repository import WebKit
    if event != WebKit.LoadEvent.FINISHED or self.step != "load":
      return
    self.step = "boot"
    self.boot_tries = 0
    GLib.timeout_add(200, self.wait_for_boot)

  def wait_for_boot(self):
    """Wait until app.js has run (it sets window.__tintito)."""
    def after(ready):
      if ready:
        self.step = "checks"
        self.checks()
      elif self.boot_tries < 75:
        self.boot_tries += 1
        GLib.timeout_add(200, self.wait_for_boot)
      else:
        self.fail("app.js never started")
    self.js("!!window.__tintito", after)
    return False

  def checks(self):
    self.js("""({
      platform: window.TinTitoNative && TinTitoNative.platform(),
      title: document.querySelector('#brandTitle')?.textContent,
      storage: (() => { try { localStorage.setItem('t', '1'); return localStorage.getItem('t'); } catch (e) { return String(e); } })(),
      desktopOption: document.querySelector('#themeSelect option[value="desktop"]')?.textContent || null,
      autostartShown: !document.querySelector('#desktopSettings').hidden,
      tray: TinTitoNative.desktop.tray,
    })""", self.after_checks)
    return False

  def after_checks(self, info):
    print("page:", info)
    if info.get("platform") != "linux":
      self.fail("TinTitoNative is not the Linux host")
    if "TinTito" not in (info.get("title") or ""):
      self.fail("the welcome screen did not render")
    if info.get("storage") != "1":
      self.fail(f"localStorage does not work: {info.get('storage')}")
    if "Tokyo Night" not in (info.get("desktopOption") or ""):
      self.fail("the Omarchy desktop theme was not offered")
    if not info.get("autostartShown"):
      self.fail("the autostart settings are hidden")
    if not info.get("tray"):
      self.fail("the page does not know about the tray")
    self.step = "connect"
    self.js(f"""(() => {{
      const sel = document.querySelector('#themeSelect');
      sel.value = 'desktop'; sel.dispatchEvent(new Event('change'));
      document.querySelector('#hostInput').value = '127.0.0.1';
      document.querySelector('#portInput').value = '{MUD_PORT}';
      document.querySelector('#connectBtn').click();
      return true;
    }})()""", lambda _: GLib.timeout_add(300, self.poll))

  def poll(self):
    self.js("""({
      state: document.querySelector('#statusPill')?.dataset.state,
      text: document.querySelector('#viewport')?.innerText || '',
      theme: document.documentElement.dataset.theme,
      bg: getComputedStyle(document.documentElement).getPropertyValue('--term-bg').trim(),
    })""", self.after_poll)
    return False

  def after_poll(self, info):
    if info.get("state") == "connected" and "TINY TITO'S KENNEL" in info.get("text", ""):
      print("connected; theme", info.get("theme"), info.get("bg"))
      if info.get("theme") != "desktop" or info.get("bg") != "#1a1b26":
        self.fail("the desktop theme was not applied")
      self.step = "command"
      self.js("""(() => {
        const cmd = document.querySelector('#cmd');
        cmd.value = 'look';
        document.querySelector('#composer').requestSubmit();
        return true;
      })()""", lambda _: GLib.timeout_add(800, self.shoot))
    elif info.get("state") == "error":
      self.fail("connection error: " + info.get("text", "")[-300:])
    else:
      GLib.timeout_add(300, self.poll)

  def shoot(self):
    from gi.repository import WebKit

    def done(view, res, *_):
      try:
        texture = view.get_snapshot_finish(res)
        SHOT.parent.mkdir(parents=True, exist_ok=True)
        texture.save_to_png(str(SHOT))
        print("screenshot:", SHOT)
      except GLib.Error as e:
        print("screenshot failed:", e.message)
      self.desktop_checks()

    self.app.view.get_snapshot(WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.NONE, None, done, None)
    return False

  def desktop_checks(self):
    """Autostart from the settings switch, and close-to-tray keeping the MUD."""
    from tintito import autostart
    self.step = "desktop"

    def after_toggle(_):
      enabled, hidden = autostart.read()
      if not (enabled and hidden):
        self.fail(f"autostart was not written: {enabled}, {hidden}")
      else:
        print("autostart entry:", autostart.autostart_path())
      autostart.write(False, False)
      self.app.window.close()
      GLib.timeout_add(300, after_close)

    def after_close():
      if self.app.window.get_visible():
        self.fail("closing the window did not hide it to the tray")
      if not self.app.bridge.sessions:
        self.fail("closing the window dropped the MUD connection")
      self.app.toggle_window()
      GLib.timeout_add(300, after_show)
      return False

    def after_show():
      if not self.app.window.get_visible():
        self.fail("the tray could not bring the window back")
      print("close to tray and back: ok")
      # Switch the desktop theme like `omarchy-theme-set` does.
      (THEME / "colors.toml").write_text('background = "#eff1f5"\nforeground = "#4c4f69"\nmode = "light"\n')
      GLib.timeout_add(1500, check_theme)
      return False

    def check_theme():
      self.js("""getComputedStyle(document.documentElement).getPropertyValue('--term-bg').trim()""", after_theme)
      return False

    def after_theme(bg):
      if bg != "#eff1f5":
        self.fail(f"the desktop theme did not follow a theme switch: {bg}")
      else:
        print("theme switch followed:", bg)
      self.finish()

    self.js("""(() => {
      document.querySelector('#autostartToggle').click();
      document.querySelector('#autostartHiddenToggle').click();
      return true;
    })()""", lambda _: GLib.timeout_add(300, lambda: after_toggle(None) or False))

  def fail(self, why):
    self.failures.append(why)
    print("FAIL:", why)
    if self.step in ("load", "boot", "connect", "command", "desktop"):
      self.finish()

  def timeout(self):
    self.fail(f"timed out at step {self.step}")
    self.finish()
    return False

  def finish(self):
    if getattr(self, "finished", False):
      return
    self.finished = True
    self.result = 1 if self.failures else 0
    self.app.quit_app()

  def run(self):
    GLib.set_prgname(tintito_app.APP_ID)
    fake_tray_host()
    self.app.run([sys.argv[0]])
    print("OK" if self.result == 0 else f"{len(self.failures)} failure(s)")
    return self.result


if __name__ == "__main__":
  sys.exit(Smoke().run())
