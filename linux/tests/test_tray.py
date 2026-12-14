"""The tray against a fake StatusNotifierWatcher on a private session bus.

Run under dbus-run-session; skipped when there is no session bus or no gi.
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
  import gi  # noqa: F401
  from gi.repository import Gio, GLib
  HAVE_GI = True
except ImportError:
  HAVE_GI = False

WATCHER_XML = """
<node><interface name="org.kde.StatusNotifierWatcher">
  <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
</interface></node>
"""


@unittest.skipUnless(HAVE_GI and os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "needs gi and a session bus")
class TrayTest(unittest.TestCase):
  def spin(self, cond, timeout=3):
    ctx = GLib.MainContext.default()
    end = GLib.get_monotonic_time() + timeout * 1_000_000
    while not cond() and GLib.get_monotonic_time() < end:
      ctx.iteration(False)
    return cond()

  def off_thread(self, fn):
    """Run a blocking D-Bus client call on another thread while the main
    loop (where the tray answers) keeps spinning."""
    import threading
    box = {}

    def run():
      try:
        box["value"] = fn()
      except Exception as e:  # noqa: BLE001
        box["error"] = e
    t = threading.Thread(target=run)
    t.start()
    self.assertTrue(self.spin(lambda: not t.is_alive(), timeout=5))
    if "error" in box:
      raise box["error"]
    return box["value"]

  def test_registers_and_serves_a_menu(self):
    from tintito.tray import Tray

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    registered = []

    def call(conn, sender, path, iface, method, params, invocation):
      registered.append(params.unpack()[0])
      invocation.return_value(None)

    info = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML).interfaces[0]
    reg = bus.register_object("/StatusNotifierWatcher", info, call, None, None)
    owner = Gio.bus_own_name_on_connection(bus, "org.kde.StatusNotifierWatcher",
                                           Gio.BusNameOwnerFlags.NONE, None, None)
    clicks, activations, available = [], [], []
    toggle = {"on": False}
    tray = Tray("io.github.bekkenes.tintito", "TinTito", "io.github.bekkenes.tintito-tray", [(1, 1, b"\xff\x00\x00\x00")], "",
                lambda: [{"id": 1, "label": "Show TinTito"}, {"separator": True},
                         {"id": 3, "label": "Start when I log in", "toggle": toggle["on"]}],
                lambda: activations.append(True), clicks.append, available.append)
    try:
      tray.start()
      self.assertTrue(self.spin(lambda: available == [True]))
      self.assertEqual(registered, [tray.bus_name])

      client = Gio.DBusConnection.new_for_address_sync(
        os.environ["DBUS_SESSION_BUS_ADDRESS"],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)

      def get(path, iface, name):
        return client.call_sync(tray.bus_name, path, "org.freedesktop.DBus.Properties", "Get",
                                GLib.Variant("(ss)", (iface, name)), None, Gio.DBusCallFlags.NONE,
                                2000, None).unpack()[0]

      def call(path, iface, method, params):
        return client.call_sync(tray.bus_name, path, iface, method, params, None,
                                Gio.DBusCallFlags.NONE, 2000, None).unpack()

      sni = "org.kde.StatusNotifierItem"
      dbm = "com.canonical.dbusmenu"
      self.assertEqual(self.off_thread(lambda: get("/StatusNotifierItem", sni, "IconName")),
                       "io.github.bekkenes.tintito-tray")
      self.assertEqual(self.off_thread(lambda: get("/StatusNotifierItem", sni, "Menu")), "/MenuBar")
      self.off_thread(lambda: call("/StatusNotifierItem", sni, "Activate", GLib.Variant("(ii)", (0, 0))))
      self.assertTrue(self.spin(lambda: activations))

      rev, (root_id, _props, children) = self.off_thread(
        lambda: call("/MenuBar", dbm, "GetLayout", GLib.Variant("(iias)", (0, -1, []))))
      self.assertEqual(root_id, 0)
      labels = [c[1].get("label") for c in children]
      self.assertEqual(labels, ["Show TinTito", None, "Start when I log in"])
      self.assertEqual(children[1][1]["type"], "separator")
      self.assertEqual(children[2][1]["toggle-type"], "checkmark")
      self.assertEqual(children[2][1]["toggle-state"], 0)

      self.off_thread(lambda: call("/MenuBar", dbm, "Event",
                                   GLib.Variant("(isvu)", (3, "clicked", GLib.Variant("s", ""), 0))))
      self.assertTrue(self.spin(lambda: clicks == [3]))

      props = self.off_thread(lambda: call("/MenuBar", dbm, "GetGroupProperties",
                                           GLib.Variant("(aias)", ([1, 3], []))))[0]
      self.assertEqual([p[0] for p in props], [1, 3])

      Gio.bus_unown_name(owner)
      owner = 0
      self.assertTrue(self.spin(lambda: available == [True, False]))
    finally:
      tray.stop()
      if owner:
        Gio.bus_unown_name(owner)
      bus.unregister_object(reg)


if __name__ == "__main__":
  unittest.main()
