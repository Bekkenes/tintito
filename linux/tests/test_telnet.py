import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tintito.telnet import (  # noqa: E402
  DO, DONT, IAC, SB, SE, WILL, WONT, OPT_CHARSET, OPT_ECHO, OPT_NAWS, OPT_TTYPE,
  TelnetFilter, TelnetSession, clean_host, encode_input, subneg,
)


class FilterTest(unittest.TestCase):
  def test_plain_text_passes_through(self):
    data, replies = TelnetFilter(80, 24).feed(b"Hello \x1b[33mTito\x1b[0m")
    self.assertEqual(data, b"Hello \x1b[33mTito\x1b[0m")
    self.assertEqual(replies, [])

  def test_escaped_iac_is_data(self):
    data, _ = TelnetFilter(80, 24).feed(bytes([65, IAC, IAC, 66]))
    self.assertEqual(data, bytes([65, 255, 66]))

  def test_naws_agreed_and_resized(self):
    f = TelnetFilter(100, 30)
    data, replies = f.feed(bytes([IAC, DO, OPT_NAWS]))
    self.assertEqual(data, b"")
    self.assertEqual(replies[0], bytes([IAC, WILL, OPT_NAWS]))
    self.assertEqual(replies[1], bytes([IAC, SB, OPT_NAWS, 0, 100, 0, 30, IAC, SE]))
    self.assertEqual(f.resize(255, 40), [bytes([IAC, SB, OPT_NAWS, 0, 255, 255, 0, 40, IAC, SE])])

  def test_unknown_options_declined(self):
    _, replies = TelnetFilter(80, 24).feed(bytes([IAC, WILL, 86, IAC, DO, 201]))
    self.assertEqual(replies, [bytes([IAC, DONT, 86]), bytes([IAC, WONT, 201])])

  def test_echo_accepted_once(self):
    f = TelnetFilter(80, 24)
    _, replies = f.feed(bytes([IAC, WILL, OPT_ECHO]))
    self.assertEqual(replies, [bytes([IAC, DO, OPT_ECHO])])
    _, replies = f.feed(bytes([IAC, WILL, OPT_ECHO]))
    self.assertEqual(replies, [])

  def test_ttype(self):
    f = TelnetFilter(80, 24)
    f.feed(bytes([IAC, DO, OPT_TTYPE]))
    _, replies = f.feed(bytes([IAC, SB, OPT_TTYPE, 1, IAC, SE]))
    self.assertEqual(replies, [subneg(OPT_TTYPE, b"\x00XTERM-256COLOR")])

  def test_charset_utf8_and_legacy(self):
    f = TelnetFilter(80, 24)
    _, replies = f.feed(bytes([IAC, WILL, OPT_CHARSET]))
    self.assertEqual(replies[0], bytes([IAC, DO, OPT_CHARSET]))
    _, replies = f.feed(bytes([IAC, SB, OPT_CHARSET, 1]) + b";ISO-8859-1;UTF-8" + bytes([IAC, SE]))
    self.assertEqual(replies, [subneg(OPT_CHARSET, b"\x02UTF-8")])
    legacy = TelnetFilter(80, 24, charset_enabled=False)
    _, replies = legacy.feed(bytes([IAC, WILL, OPT_CHARSET]))
    self.assertEqual(replies, [bytes([IAC, DONT, OPT_CHARSET])])

  def test_split_sequences(self):
    f = TelnetFilter(80, 24)
    out = b""
    for b in bytes([65, IAC]) + bytes([DO]) + bytes([OPT_NAWS, 66]):
      data, _ = f.feed(bytes([b]))
      out += data
    self.assertEqual(out, b"AB")
    self.assertTrue(f.naws)


class HelpersTest(unittest.TestCase):
  def test_clean_host(self):
    self.assertEqual(clean_host("  aardwolf.org "), "aardwolf.org")
    self.assertEqual(clean_host("[::1]"), "::1")
    for bad in ("", "a b", "x/y", "u@h", None, "a" * 254):
      self.assertIsNone(clean_host(bad))

  def test_encode_input_escapes_iac(self):
    self.assertEqual(encode_input("hei ÿ"), "hei ÿ".encode())
    self.assertEqual(encode_input("x"), b"x")


class Recorder:
  def __init__(self):
    self.statuses = []
    self.data = b""
    self.closed = threading.Event()
    self.lock = threading.Lock()

  def on_status(self, text):
    self.statuses.append(json.loads(text))

  def on_data(self, data):
    with self.lock:
      self.data += data

  def on_closed(self):
    self.closed.set()


def wait_for(cond, timeout=5):
  end = time.time() + timeout
  while time.time() < end:
    if cond():
      return True
    time.sleep(0.02)
  return False


class SessionTest(unittest.TestCase):
  def test_round_trip_against_a_mock_mud(self):
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    rec = Recorder()
    session = TelnetSession("127.0.0.1", port, False, 100, 30, True, rec)
    session.start()
    mud, _ = server.accept()
    mud.settimeout(5)
    try:
      self.assertTrue(wait_for(lambda: any(s["state"] == "connected" for s in rec.statuses)))
      mud.sendall(bytes([IAC, DO, OPT_NAWS]) + "Hello \x1b[33mTito\x1b[0m\r\n".encode())
      self.assertEqual(mud.recv(3), bytes([IAC, WILL, OPT_NAWS]))
      naws = b""
      while len(naws) < 9:
        naws += mud.recv(9 - len(naws))
      self.assertEqual(naws, bytes([IAC, SB, OPT_NAWS, 0, 100, 0, 30, IAC, SE]))
      self.assertTrue(wait_for(lambda: b"Tito" in rec.data))
      session.input("look")
      self.assertEqual(mud.recv(64), b"look\r\n")
      session.input_bytes(b"caf\xe9 \xff")
      self.assertEqual(mud.recv(64), b"caf\xe9 \xff\xff\r\n")
      mud.sendall(bytes([IAC, WILL, OPT_ECHO]))
      self.assertTrue(wait_for(lambda: {"type": "echo", "server": True} in rec.statuses))
      mud.sendall(bytes([IAC, WONT, OPT_ECHO]))
      self.assertTrue(wait_for(lambda: {"type": "echo", "server": False} in rec.statuses))
      mud.close()
      self.assertTrue(rec.closed.wait(5))
      self.assertEqual(rec.statuses[-1]["state"], "closed")
      self.assertEqual(rec.statuses[0], {"type": "status", "state": "connecting", "host": "127.0.0.1",
                                         "port": port, "tls": False})
    finally:
      session.close()
      server.close()

  def test_refused_connection_reports_an_error(self):
    sock = socket.create_server(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    rec = Recorder()
    TelnetSession("127.0.0.1", port, False, 80, 24, True, rec).start()
    self.assertTrue(rec.closed.wait(5))
    self.assertEqual(rec.statuses[-1]["state"], "error")
    self.assertIn("Could not connect", rec.statuses[-1]["message"])

  def test_close_from_ui_sends_no_status(self):
    server = socket.create_server(("127.0.0.1", 0))
    rec = Recorder()
    session = TelnetSession("127.0.0.1", server.getsockname()[1], False, 80, 24, True, rec)
    session.start()
    mud, _ = server.accept()
    try:
      self.assertTrue(wait_for(lambda: any(s["state"] == "connected" for s in rec.statuses)))
      session.close()
      self.assertTrue(rec.closed.wait(5))
      self.assertEqual([s["state"] for s in rec.statuses], ["connecting", "connected"])
    finally:
      mud.close()
      server.close()


if __name__ == "__main__":
  unittest.main()
