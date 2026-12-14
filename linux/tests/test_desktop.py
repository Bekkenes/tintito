import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from tintito import autostart, desktop_theme  # noqa: E402

FIXTURE = HERE / "fixtures/omarchy/current/theme"


class ThemeTest(unittest.TestCase):
  def test_reads_omarchy_colors(self):
    theme = desktop_theme.current_theme(env={"TINTITO_THEME_DIR": str(FIXTURE)})
    self.assertEqual(theme["name"], "Tokyo Night")
    self.assertEqual(theme["mode"], "dark")
    v = theme["vars"]
    self.assertEqual(v["--term-bg"], "#1a1b26")
    self.assertEqual(v["--term-fg"], "#a9b1d6")
    self.assertEqual(v["--accent"], "#7aa2f7")
    self.assertEqual(v["--ansi-1"], "#f7768e")
    self.assertEqual(v["--ansi-9"], "#ff7a93")
    self.assertEqual(v["--ansi-15"], "#c0caf5")
    self.assertEqual(len([k for k in v if k.startswith("--ansi-")]), 16)

  def test_finds_the_state_dir_first(self):
    with tempfile.TemporaryDirectory() as home:
      state = Path(home) / ".local/state/omarchy/current/theme"
      config = Path(home) / ".config/omarchy/current/theme"
      state.mkdir(parents=True)
      config.mkdir(parents=True)
      (state / "colors.toml").write_text('background = "#ffffff"\nforeground = "#000000"\nmode = "light"\n')
      (config / "colors.toml").write_text('background = "#000000"\nforeground = "#ffffff"\n')
      theme = desktop_theme.current_theme(home=home, env={})
      self.assertEqual(theme["mode"], "light")
      self.assertEqual(theme["vars"]["--term-bg"], "#ffffff")

  def test_falls_back_to_alacritty_toml(self):
    with tempfile.TemporaryDirectory() as d:
      Path(d, "alacritty.toml").write_text(
        '[colors.primary]\nbackground = "0x101010"\nforeground = "#e0e0e0"\n'
        '[colors.normal]\nred = "#ff0000"\nblue = "#0000ff"\n')
      theme = desktop_theme.current_theme(env={"TINTITO_THEME_DIR": d, "XDG_STATE_HOME": d, "XDG_CONFIG_HOME": d})
      self.assertEqual(theme["vars"]["--term-bg"], "#101010")
      self.assertEqual(theme["vars"]["--ansi-1"], "#ff0000")
      self.assertEqual(theme["vars"]["--accent"], "#0000ff")

  def test_no_theme(self):
    with tempfile.TemporaryDirectory() as home:
      self.assertIsNone(desktop_theme.current_theme(home=home, env={}))


class AutostartTest(unittest.TestCase):
  def test_on_hidden_off(self):
    with tempfile.TemporaryDirectory() as d:
      env = {"XDG_CONFIG_HOME": d}
      self.assertEqual(autostart.read(env), (False, False))
      autostart.write(True, True, "/usr/bin/tintito", env)
      self.assertEqual(autostart.read(env), (True, True))
      text = autostart.autostart_path(env).read_text()
      self.assertIn("Exec=/usr/bin/tintito --hidden", text)
      self.assertIn("Icon=io.github.bekkenes.tintito", text)
      autostart.write(True, False, "/usr/bin/tintito", env)
      self.assertEqual(autostart.read(env), (True, False))
      autostart.write(False, False, "/usr/bin/tintito", env)
      self.assertFalse(autostart.autostart_path(env).exists())

  def test_does_not_delete_a_users_own_entry(self):
    with tempfile.TemporaryDirectory() as d:
      env = {"XDG_CONFIG_HOME": d}
      path = autostart.autostart_path(env)
      path.parent.mkdir(parents=True)
      path.write_text("[Desktop Entry]\nType=Application\nExec=tintito\n")
      autostart.write(False, False, env=env)
      self.assertTrue(path.exists())
      self.assertEqual(autostart.read(env), (False, False))


class PackagingTest(unittest.TestCase):
  def test_versions_agree(self):
    import re
    from tintito import VERSION
    linux = HERE.parent
    pkgbuild = (linux / "packaging/arch/PKGBUILD").read_text()
    self.assertEqual(re.search(r"^pkgver=(.+)$", pkgbuild, re.M).group(1), VERSION)
    metainfo = (linux / "data/io.github.bekkenes.tintito.metainfo.xml").read_text()
    self.assertIn(f'<release version="{VERSION}"', metainfo)

  def test_desktop_entry_matches_the_app_id(self):
    from tintito import APP_ID
    entry = (HERE.parent / f"data/{APP_ID}.desktop").read_text()
    self.assertIn(f"Icon={APP_ID}\n", entry)
    self.assertIn(f"StartupWMClass={APP_ID}\n", entry)
    self.assertTrue((HERE.parent / f"icons/hicolor/256x256/apps/{APP_ID}.png").is_file())
    self.assertTrue((HERE.parent / f"icons/hicolor/22x22/apps/{APP_ID}-tray.png").is_file())


if __name__ == "__main__":
  unittest.main()
