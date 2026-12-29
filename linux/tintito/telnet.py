"""Direct telnet (and telnet over TLS) for the Linux shell.

A port of android/.../TelnetFilter.java and TelnetSession.java, which in
turn port server/telnet.js. The session reports the same JSON status
messages the Bun bridge sends, so public/transport.js and app.js see no
difference. No GTK here: callbacks arrive on the session's own thread and
the caller moves them to the main loop.
"""

import json
import re
import socket
import ssl
import threading

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
OPT_ECHO, OPT_SGA, OPT_TTYPE, OPT_NAWS, OPT_CHARSET = 1, 3, 24, 31, 42

TTYPE_IS, TTYPE_SEND = 0, 1
CHARSET_REQUEST, CHARSET_ACCEPTED, CHARSET_REJECTED = 1, 2, 3
MAX_SUBNEG = 8192
CONNECT_TIMEOUT = 12.0

_DATA, _IAC, _OPT, _SB, _SB_IAC = range(5)


def subneg(option, payload):
  """IAC SB option payload IAC SE, doubling 255s inside (RFC 1073)."""
  out = bytearray([IAC, SB, option])
  for b in payload:
    out.append(b)
    if b == IAC:
      out.append(IAC)
  out += bytes([IAC, SE])
  return bytes(out)


def _ascii(text):
  return bytes(ord(c) if 0x20 <= ord(c) <= 0x7E else ord("?") for c in text)


def encode_input(text):
  """UTF-8 with IAC bytes escaped, as RFC 854 requires."""
  return escape_iac(text.encode("utf-8", "replace"))


def escape_iac(data):
  """Double every IAC byte, so 0xFF (ÿ in Windows-1252) stays data."""
  return data.replace(b"\xff", b"\xff\xff")


def clamp(value, low, high, fallback):
  try:
    value = int(value)
  except (TypeError, ValueError):
    return fallback
  if value <= 0:
    return fallback
  return max(low, min(high, value))


class TelnetFilter:
  """Strips telnet commands and answers NAWS, TTYPE, CHARSET, ECHO, SGA.

  Everything else (MCCP, MXP, GMCP, MSDP, ...) is declined so the MUD sends
  plain text.
  """

  def __init__(self, cols, rows, terminal_type="XTERM-256COLOR", charset_enabled=True):
    self._set_size(cols, rows)
    self.terminal_type = (terminal_type or "XTERM-256COLOR")[:40]
    self.charset_enabled = charset_enabled
    self.local = {}
    self.remote = {}
    self.sb = bytearray()
    self.state = _DATA
    self.cmd = 0
    self.naws = False
    self.charset_agreed = False
    self.replies = []
    self.lock = threading.Lock()

  def _set_size(self, cols, rows):
    self.cols = max(2, min(65535, cols))
    self.rows = max(2, min(65535, rows))

  def resize(self, cols, rows):
    """New window size; returns the NAWS message to send, if agreed."""
    with self.lock:
      self._set_size(cols, rows)
      return [self._naws()] if self.naws else []

  @property
  def server_echo(self):
    """True while the server echoes input itself, as MUDs do for passwords."""
    return bool(self.remote.get(OPT_ECHO))

  def feed(self, data):
    """Returns (terminal bytes, list of replies to write back)."""
    with self.lock:
      self.replies = []
      out = bytearray()
      for b in data:
        st = self.state
        if st == _DATA:
          if b == IAC:
            self.state = _IAC
          else:
            out.append(b)
        elif st == _IAC:
          if b == IAC:
            out.append(IAC)
            self.state = _DATA
          elif b in (DO, DONT, WILL, WONT):
            self.cmd = b
            self.state = _OPT
          elif b == SB:
            self.sb.clear()
            self.state = _SB
          else:
            self.state = _DATA  # GA, NOP, DM, ...
        elif st == _OPT:
          self._negotiate(self.cmd, b)
          self.state = _DATA
        elif st == _SB:
          if b == IAC:
            self.state = _SB_IAC
          elif len(self.sb) < MAX_SUBNEG:
            self.sb.append(b)
        elif st == _SB_IAC:
          if b == SE:
            self._subnegotiate(bytes(self.sb))
            self.sb.clear()
            self.state = _DATA
          elif b == IAC:
            if len(self.sb) < MAX_SUBNEG:
              self.sb.append(IAC)
            self.state = _SB
          else:
            self.state = _SB
      return bytes(out), self.replies

  def _reply(self, cmd, opt):
    self.replies.append(bytes([IAC, cmd, opt]))

  def _negotiate(self, cmd, opt):
    if cmd == DO:
      if self.local.get(opt):
        return
      allowed = opt in (OPT_NAWS, OPT_TTYPE, OPT_SGA) or (opt == OPT_CHARSET and self.charset_enabled)
      if not allowed:
        self._reply(WONT, opt)
        return
      self.local[opt] = True
      self._reply(WILL, opt)
      if opt == OPT_NAWS:
        self.naws = True
        self.replies.append(self._naws())
      elif opt == OPT_CHARSET:
        self.charset_agreed = True
    elif cmd == WILL:
      if self.remote.get(opt):
        return
      allowed = opt in (OPT_ECHO, OPT_SGA) or (opt == OPT_CHARSET and self.charset_enabled)
      if not allowed:
        self._reply(DONT, opt)
        return
      self.remote[opt] = True
      self._reply(DO, opt)
      if opt == OPT_CHARSET:
        self.charset_agreed = True
        # RFC 2066: the client asks for its preferred encoding.
        self.replies.append(subneg(OPT_CHARSET, bytes([CHARSET_REQUEST]) + b"UTF-8"))
    elif cmd == WONT:
      self.remote[opt] = False
    elif cmd == DONT:
      self.local[opt] = False
      if opt == OPT_NAWS:
        self.naws = False

  def _subnegotiate(self, payload):
    if len(payload) < 2:
      return
    option, sub = payload[0], payload[1]
    if option == OPT_TTYPE and sub == TTYPE_SEND:
      self.replies.append(subneg(OPT_TTYPE, bytes([TTYPE_IS]) + _ascii(self.terminal_type)))
    elif option == OPT_CHARSET and self.charset_enabled and sub == CHARSET_REQUEST:
      offered = payload[2:].decode("latin-1")
      has_utf8 = any(re.fullmatch(r"(?i)utf-?8", n) for n in re.split(r"[;\x00 ]+", offered) if n)
      verdict = CHARSET_ACCEPTED if has_utf8 else CHARSET_REJECTED
      self.replies.append(subneg(OPT_CHARSET, bytes([verdict]) + b"UTF-8"))

  def _naws(self):
    c, r = self.cols, self.rows
    return subneg(OPT_NAWS, bytes([(c >> 8) & 255, c & 255, (r >> 8) & 255, r & 255]))


def clean_host(text):
  """Trim and check a host name or address; None if it cannot be one."""
  if text is None:
    return None
  h = str(text).strip()
  if h.startswith("[") and h.endswith("]"):
    h = h[1:-1]
  if not h or len(h) > 253:
    return None
  if any(c.isspace() or c in "/\\@?#" for c in h):
    return None
  return h


class TelnetSession:
  """One connection to a MUD.

  listener needs on_status(json_text), on_data(bytes) and on_closed().
  They are called from the session's reader thread.
  """

  def __init__(self, host, port, tls, cols, rows, utf8, listener, ssl_context=None):
    self.host = host
    self.port = port
    self.tls = tls
    self.listener = listener
    self.ssl_context = ssl_context
    self.filter = TelnetFilter(clamp(cols, 20, 300, 80), clamp(rows, 8, 200, 24),
                               "XTERM-256COLOR", utf8)
    self._lock = threading.Lock()
    self._write_lock = threading.Lock()
    self._sock = None
    self._closed = False
    self._connected = False

  def start(self):
    threading.Thread(target=self._run, name=f"tintito-{self.host}:{self.port}", daemon=True).start()

  def _run(self):
    self._status("connecting")
    try:
      raw = socket.create_connection((self.host, self.port), timeout=CONNECT_TIMEOUT)
    except socket.gaierror:
      self._finish("error", f"Could not resolve {self.host}.")
      return
    except (socket.timeout, TimeoutError):
      self._finish("error", f"Timed out connecting to {self.host}:{self.port}.")
      return
    except OSError as e:
      self._finish("error", f"Could not connect to {self.host}:{self.port}: {_reason(e)}")
      return
    sock = raw
    try:
      with self._lock:
        if self._closed:
          raw.close()
          return
        self._sock = raw
      raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
      raw.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
      if self.tls:
        ctx = self.ssl_context or ssl.create_default_context()
        sock = ctx.wrap_socket(raw, server_hostname=self.host)
        with self._lock:
          if self._closed:
            sock.close()
            return
          self._sock = sock
      sock.settimeout(None)
      with self._lock:
        if self._closed:
          return
        self._connected = True
      self._status("connected")
      echo = False
      while True:
        chunk = sock.recv(16384)
        if not chunk:
          break
        data, replies = self.filter.feed(chunk)
        for reply in replies:
          self._write(reply)
        if self.filter.server_echo != echo:
          echo = not echo
          self.listener.on_status(json.dumps({"type": "echo", "server": echo}))
        if data:
          self.listener.on_data(data)
      self._finish("closed", "The MUD closed the connection.")
    except ssl.SSLCertVerificationError as e:
      self._finish("error", f"TLS failed: {e.verify_message or 'the certificate was not accepted.'}")
    except ssl.SSLError as e:
      self._finish("error", f"TLS failed: {_reason(e)}")
    except (socket.timeout, TimeoutError):
      self._finish("error", f"Timed out connecting to {self.host}:{self.port}.")
    except OSError as e:
      if self._connected:
        self._finish("closed", f"The connection dropped: {_reason(e)}")
      else:
        self._finish("error", f"Could not connect to {self.host}:{self.port}: {_reason(e)}")

  def input(self, text):
    """A line the player typed; CRLF is added."""
    self._write(encode_input(str(text)[:4096] + "\r\n"))

  def input_bytes(self, data):
    """A line the UI has already encoded for a non-UTF-8 MUD; CRLF is added."""
    self._write(escape_iac(data[:4096] + b"\r\n"))

  def raw(self, text):
    """Raw terminal replies such as device status reports."""
    self._write(encode_input(str(text)[:1024]))

  def resize(self, cols, rows):
    for msg in self.filter.resize(clamp(cols, 20, 300, 80), clamp(rows, 8, 200, 24)):
      self._write(msg)

  def _write(self, data):
    with self._lock:
      sock = self._sock if self._connected and not self._closed else None
    if sock is None:
      return
    try:
      with self._write_lock:
        sock.sendall(data)
    except OSError as e:
      self._finish("closed", f"The connection dropped: {_reason(e)}")

  def close(self):
    """Close from the UI side; no status message is sent."""
    with self._lock:
      if self._closed:
        return
      self._closed = True
      sock = self._sock
    self._shutdown(sock)

  @property
  def closed(self):
    with self._lock:
      return self._closed

  def _finish(self, state, message):
    with self._lock:
      if self._closed:
        return
      self._closed = True
      sock = self._sock
    self._status(state, message)
    self._shutdown(sock)

  def _shutdown(self, sock):
    if sock is not None:
      try:
        sock.shutdown(socket.SHUT_RDWR)
      except OSError:
        pass
      try:
        sock.close()
      except OSError:
        pass
    self.listener.on_closed()

  def _status(self, state, message=None):
    msg = {"type": "status", "state": state, "host": self.host, "port": self.port, "tls": self.tls}
    if message is not None:
      msg["message"] = message
    self.listener.on_status(json.dumps(msg))


def _reason(e):
  text = getattr(e, "strerror", None) or str(e)
  text = text.strip() or "network error"
  return text if text.endswith(".") else text + "."
