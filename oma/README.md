# TinTito for Omalauncher

This folder is the Omalauncher store edition of TinTito: a direct telnet/TLS
MUD client that runs in the launcher's embedded terminal. It is **not** a
replacement for the browser PWA at the repository root; it is a second install
path for people who live in the launcher.

- `tintito-tui.py` — self-contained Python 3 terminal client (telnet NAWS,
  TTYPE, CHARSET, ECHO/SGA; ANSI passthrough; TLS with the system CA store).
- `app.template.owl` — the OWL app: setup screen, presets, TLS toggle, text
  size, and the embedded `Terminal`.
- `app.owl` — generated, self-contained store app (client + icon embedded).
- `preview.png` — the store preview, rendered from a real terminal session.
- `build.py` — regenerates `app.owl` after changing the template, client, or
  `assets/icon-oma-192.png`.

Build:

```sh
python3 oma/build.py
java -jar path/to/owl.jar check oma/app.owl
```

Controls: tap the terminal to type. Input is edited locally and sent as a
whole line on Enter, like other MUD clients: Backspace, `Ctrl-U` (clear the
line), `Ctrl-W` (delete a word) and `Ctrl-C` (clear the line) work, and ↑/↓
browse the last 200 commands. When the MUD turns on server echo (`WILL ECHO`,
usually a password prompt) the input is hidden and kept out of the history.
Typing `/quit` (or `/q`) on its own line, or `Ctrl-]`, disconnects without sending anything to the MUD, and the title-bar back chevron returns to the setup
screen. Packages: `python`.

Tests for the client's line editor:

```sh
python3 -m unittest discover -s test -p '*_test.py'
```

The demo MUD (`bun run demo`) has a `password` command for trying the hidden
prompt.

The store copy lives under `apps/bekkenes/tintito/` in
[SimonSchubert/omarchy-widgets](https://github.com/SimonSchubert/omarchy-widgets);
the submission is [PR #263](https://github.com/SimonSchubert/omarchy-widgets/pull/263).
