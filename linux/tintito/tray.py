"""A tray icon over D-Bus: StatusNotifierItem plus a com.canonical.dbusmenu menu.

This is what Waybar (Omarchy, most Hyprland and Sway setups), KDE Plasma,
and GNOME with the AppIndicator extension show. Written with plain Gio, so
there is no libappindicator dependency. Without a StatusNotifierWatcher on
the bus the tray simply reports itself unavailable.
"""

import os

from gi.repository import Gio, GLib

WATCHER = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"

ITEM_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="ContextMenu"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="Activate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="Scroll"><arg name="delta" type="i" direction="in"/><arg name="orientation" type="s" direction="in"/></method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg name="status" type="s"/></signal>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" name="parentId" direction="in"/>
      <arg type="i" name="recursionDepth" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="u" name="revision" direction="out"/>
      <arg type="(ia{sv}av)" name="layout" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="a(ia{sv})" name="properties" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="name" direction="in"/>
      <arg type="v" name="value" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="eventId" direction="in"/>
      <arg type="v" name="data" direction="in"/>
      <arg type="u" name="timestamp" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" name="events" direction="in"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg type="i" name="id" direction="in"/>
      <arg type="b" name="needUpdate" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="ai" name="updatesNeeded" direction="out"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg type="a(ia{sv})" name="updatedProps"/>
      <arg type="a(ias)" name="removedProps"/>
    </signal>
    <signal name="LayoutUpdated">
      <arg type="u" name="revision"/>
      <arg type="i" name="parent"/>
    </signal>
    <signal name="ItemActivationRequested">
      <arg type="i" name="id"/>
      <arg type="u" name="timestamp"/>
    </signal>
  </interface>
</node>
"""


def _s(text):
  return GLib.Variant("s", text)


class Tray:
  """The tray icon and its menu.

  menu_items() returns a list of dicts: {"id", "label"} or
  {"id", "label", "toggle": bool, "enabled": bool} or {"separator": True}.
  on_activate() runs on a left click; on_menu(id) on a menu choice.
  on_available(bool) reports whether a tray host is there to show us.
  """

  def __init__(self, app_id, title, icon_name, icon_pixmaps, icon_theme_path, menu_items, on_activate,
               on_menu, on_available=None):
    self.app_id = app_id
    self.icon_name = icon_name
    self.title = title
    self.icon_pixmaps = icon_pixmaps or []
    self.icon_theme_path = icon_theme_path or ""
    self.menu_items = menu_items
    self.on_activate = on_activate
    self.on_menu = on_menu
    self.on_available = on_available or (lambda available: None)
    self.tooltip = ""
    self.revision = 1
    self.available = False
    self.bus = None
    self.bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
    self._owner_id = 0
    self._watch_id = 0
    self._regs = []

  # ------------------------------------------------------------ lifecycle

  def start(self):
    try:
      self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error:
      self.on_available(False)
      return
    item_info = Gio.DBusNodeInfo.new_for_xml(ITEM_XML).interfaces[0]
    menu_info = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
    self._regs.append(self.bus.register_object(ITEM_PATH, item_info, self._item_call, self._item_prop, None))
    self._regs.append(self.bus.register_object(MENU_PATH, menu_info, self._menu_call, self._menu_prop, None))
    self._owner_id = Gio.bus_own_name_on_connection(
      self.bus, self.bus_name, Gio.BusNameOwnerFlags.NONE, None, None)
    self._watch_id = Gio.bus_watch_name_on_connection(
      self.bus, WATCHER, Gio.BusNameWatcherFlags.NONE, self._watcher_appeared, self._watcher_vanished)

  def stop(self):
    if not self.bus:
      return
    if self._watch_id:
      Gio.bus_unwatch_name(self._watch_id)
      self._watch_id = 0
    if self._owner_id:
      Gio.bus_unown_name(self._owner_id)
      self._owner_id = 0
    for reg in self._regs:
      self.bus.unregister_object(reg)
    self._regs = []

  def _watcher_appeared(self, bus, name, owner):
    bus.call(WATCHER, WATCHER_PATH, WATCHER, "RegisterStatusNotifierItem",
             GLib.Variant("(s)", (self.bus_name,)), None, Gio.DBusCallFlags.NONE, 3000, None,
             self._registered)

  def _registered(self, bus, result):
    try:
      bus.call_finish(result)
      ok = True
    except GLib.Error:
      ok = False
    self._set_available(ok)

  def _watcher_vanished(self, bus, name):
    self._set_available(False)

  def _set_available(self, available):
    if available != self.available:
      self.available = available
      self.on_available(available)

  # ------------------------------------------------------------ updates

  def set_tooltip(self, text):
    if text != self.tooltip:
      self.tooltip = text
      self._emit(ITEM_PATH, "org.kde.StatusNotifierItem", "NewToolTip", None)

  def refresh_menu(self):
    self.revision += 1
    self._emit(MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated", GLib.Variant("(ui)", (self.revision, 0)))

  def _emit(self, path, iface, signal, params):
    if self.bus:
      try:
        self.bus.emit_signal(None, path, iface, signal, params)
      except GLib.Error:
        pass

  # ------------------------------------------------------------ StatusNotifierItem

  def _item_prop(self, conn, sender, path, iface, name):
    pixmaps = GLib.Variant("a(iiay)", self.icon_pixmaps)
    values = {
      "Category": _s("ApplicationStatus"),
      "Id": _s("tintito"),
      "Title": _s(self.title),
      "Status": _s("Active"),
      "WindowId": GLib.Variant("i", 0),
      "IconName": _s(self.icon_name),
      "IconThemePath": _s(self.icon_theme_path),
      "IconPixmap": pixmaps,
      "OverlayIconName": _s(""),
      "AttentionIconName": _s(""),
      "ToolTip": GLib.Variant("(sa(iiay)ss)", (self.icon_name, [], self.title, self.tooltip)),
      "ItemIsMenu": GLib.Variant("b", False),
      "Menu": GLib.Variant("o", MENU_PATH),
    }
    return values.get(name)

  def _item_call(self, conn, sender, path, iface, method, params, invocation):
    if method in ("Activate", "SecondaryActivate"):
      GLib.idle_add(self._once(self.on_activate))
    invocation.return_value(None)

  @staticmethod
  def _once(fn, *args):
    def run():
      fn(*args)
      return False
    return run

  # ------------------------------------------------------------ dbusmenu

  def _menu_prop(self, conn, sender, path, iface, name):
    values = {
      "Version": GLib.Variant("u", 3),
      "TextDirection": _s("ltr"),
      "Status": _s("normal"),
      "IconThemePath": GLib.Variant("as", [self.icon_theme_path] if self.icon_theme_path else []),
    }
    return values.get(name)

  def _props(self, item):
    if item.get("separator"):
      return {"type": _s("separator")}
    props = {
      "label": _s(item["label"]),
      "enabled": GLib.Variant("b", item.get("enabled", True)),
      "visible": GLib.Variant("b", True),
    }
    if "toggle" in item:
      props["toggle-type"] = _s("checkmark")
      props["toggle-state"] = GLib.Variant("i", 1 if item["toggle"] else 0)
    return props

  def _items(self):
    items = self.menu_items()
    for i, item in enumerate(items):
      if item.get("separator"):
        item["id"] = 1000 + i
    return items

  def layout(self):
    children = [GLib.Variant("(ia{sv}av)", (item["id"], self._props(item), [])) for item in self._items()]
    root = (0, {"children-display": _s("submenu")}, children)
    return GLib.Variant("(u(ia{sv}av))", (self.revision, root))

  def _menu_call(self, conn, sender, path, iface, method, params, invocation):
    if method == "GetLayout":
      invocation.return_value(self.layout())
    elif method == "GetGroupProperties":
      ids = params.unpack()[0]
      items = {item["id"]: item for item in self._items()}
      if 0 in ids:
        items[0] = None
      out = []
      for i in ids:
        if i == 0:
          out.append((0, {"children-display": _s("submenu")}))
        elif i in items:
          out.append((i, self._props(items[i])))
      invocation.return_value(GLib.Variant("(a(ia{sv}))", (out,)))
    elif method == "GetProperty":
      item_id, name = params.unpack()
      item = next((it for it in self._items() if it["id"] == item_id), None)
      value = self._props(item).get(name) if item else None
      if value is None:
        invocation.return_dbus_error("com.canonical.dbusmenu.Error", "No such property")
      else:
        invocation.return_value(GLib.Variant("(v)", (value,)))
    elif method == "Event":
      item_id, event_id, _data, _ts = params.unpack()
      if event_id == "clicked":
        GLib.idle_add(self._once(self.on_menu, item_id))
      invocation.return_value(None)
    elif method == "EventGroup":
      for item_id, event_id, _data, _ts in params.unpack()[0]:
        if event_id == "clicked":
          GLib.idle_add(self._once(self.on_menu, item_id))
      invocation.return_value(GLib.Variant("(ai)", ([],)))
    elif method == "AboutToShow":
      invocation.return_value(GLib.Variant("(b)", (False,)))
    elif method == "AboutToShowGroup":
      invocation.return_value(GLib.Variant("(aiai)", ([], [])))
    else:
      invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)


def pixmaps_from_file(path, sizes=(22, 32, 48, 64)):
  """IconPixmap data (ARGB32, network byte order) so the icon shows even
  when it is not installed in the icon theme yet."""
  try:
    from gi.repository import GdkPixbuf
    base = GdkPixbuf.Pixbuf.new_from_file(str(path))
  except Exception:  # noqa: BLE001 - any failure just means no pixmap
    return []
  out = []
  for size in sizes:
    pb = base.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR)
    if not pb.get_has_alpha():
      pb = pb.add_alpha(False, 0, 0, 0)
    rowstride, data = pb.get_rowstride(), pb.get_pixels()
    argb = bytearray()
    for y in range(size):
      row = data[y * rowstride:y * rowstride + size * 4]
      for x in range(0, size * 4, 4):
        r, g, b, a = row[x:x + 4]
        argb += bytes((a, r, g, b))
    out.append((size, size, bytes(argb)))
  return out
