# TinTito for Linux

The TinTito web UI (`public/`) in a GTK 4 + WebKitGTK 6 window, with telnet and TLS handled natively in Python, so no bridge is needed. It works on any Linux desktop, and it is made to feel at home on tiling window managers such as Hyprland (Omarchy), Sway, niri and i3.

- **Direct connections**: telnet with NAWS, TTYPE, CHARSET, ECHO and SGA, and TLS checked against the system's certificates. The same code path as the Android app (`tintito/telnet.py` ports `TelnetSession.java`).
- **Tiling friendly**: Wayland native, no minimum size, and no client-side title bar on Hyprland, Sway, niri, river, i3 and friends (set `TINTITO_DECORATIONS=1` to get it back, or `0` to drop it elsewhere). The app id and X11 class are both `io.github.bekkenes.tintito`.
- **Tray icon** over StatusNotifierItem: shows in the Omarchy bar, Waybar, KDE Plasma, and GNOME with the AppIndicator extension. Left click shows or hides the window; the menu has start-at-login switches and Quit. While the tray is there, closing the window keeps TinTito and your MUD connection running in it.
- **Start at login**, optionally hidden in the tray, from the tray menu or Settings. It writes a standard XDG autostart entry (`~/.config/autostart/io.github.bekkenes.tintito.desktop`).
- **Desktop theme**: on Omarchy, Settings → Theme gets a "Desktop" option that uses the current Omarchy theme's colours and follows theme switches live.
- **Launcher entry**: a `.desktop` file, icons and AppStream metainfo, so it shows up in Walker, Rofi, Fuzzel, GNOME and KDE menus.

## Install

### Arch Linux and Omarchy

Every change on `main` publishes a test package as the [Linux preview](https://github.com/Bekkenes/tintito/releases/tag/linux-preview) pre-release:

```bash
sudo pacman -U https://github.com/Bekkenes/tintito/releases/download/linux-preview/tintito-0.3.0-1-any.pkg.tar.zst
```

Releases (`v*` tags) get the package attached too. To build it yourself, use [`packaging/arch/PKGBUILD`](packaging/arch/PKGBUILD), which is ready for the AUR:

```bash
cd linux/packaging/arch
makepkg -si
```

### Other distributions

Install the dependencies, then `make install`:

| Distribution | Packages |
| --- | --- |
| Debian 13, Ubuntu 24.04+ | `python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0 gir1.2-soup-3.0` |
| Fedora | `python3-gobject gtk4 webkitgtk6.0 libsoup3` |
| openSUSE | `python3-gobject typelib-1_0-WebKit-6_0 typelib-1_0-Gtk-4_0` |

```bash
cd linux
make install PREFIX=~/.local     # just for you
sudo make install PREFIX=/usr    # or for everyone
```

`make uninstall` with the same `PREFIX` removes it again.

## Hyprland and Omarchy tips

The window matches `io.github.bekkenes.tintito` as both class and app id, so a window rule can float or place it. On Omarchy, for example in `~/.config/hypr/hyprland.lua`:

```lua
o.window("io\\.github\\.bekkenes\\.tintito", { workspace = 4 })
```

Start at login uses XDG autostart, which uwsm (and so Omarchy) runs. If your session does not, start it from your compositor instead, for example `o.launch_on_start("tintito --hidden")` in `~/.config/hypr/autostart.lua`, or `exec-once = tintito --hidden` in a classic `hyprland.conf`.

`tintito --hidden` starts in the tray. If no tray shows up within a few seconds, the window opens anyway, so TinTito is never left running out of sight.

## Develop

```bash
cd linux
make run      # runs from the source tree, using ../public
make check    # unit tests: telnet, theme, autostart, and the tray over D-Bus (when a session bus is there)
```

`make smoke` starts the real app, connects to the demo world (`bun run demo` in the repo root) and checks the theme, autostart and close-to-tray. CI runs it under Xvfb with `dbus-run-session`, and builds and installs the Arch package in an Arch container.

`TINTITO_DEBUG=1` turns on the WebKit inspector (right click → Inspect Element). `linux/tools/icons.py` regenerates the icons from the shared artwork.

## How it fits together

```text
public/ (shared UI) ── window.TinTitoNative ──▶ tintito/app.py ──▶ tintito/telnet.py ──TCP/TLS──▶ MUD
                          (injected script,      (GTK window,        (one thread per
                           postMessage)           tray, theme)        connection)
```

The page is served from a private `tintito://app/` origin with the same Content-Security-Policy as the Android app, so it can't load anything from the network. Links to websites open in your browser.
