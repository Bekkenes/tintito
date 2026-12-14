#!/usr/bin/env python3
# TinTito terminal client for Omalauncher. Direct telnet or TLS; no bridge.
import codecs, os, sys, socket, ssl, select, signal, termios, tty

IAC = 255
DONT = 254
DO = 253
WONT = 252
WILL = 251
SB = 250
SE = 240
ECHO = 1
SGA = 3
TTYPE = 24
NAWS = 31
CHARSET = 42
TTYPE_IS = 0
TTYPE_SEND = 1
CHARSET_REQUEST = 1
CHARSET_ACCEPTED = 2
CHARSET_REJECTED = 3

CR = 13
LF = 10
BS = 8
DEL = 127
CTRL_C = 3
CTRL_U = 21
CTRL_W = 23
CTRL_RIGHT_BRACKET = 29
CRLF = bytes([13, 10])
NEWLINE = chr(13) + chr(10)
ESC = chr(27)
BEL = chr(7)
SAVE_CURSOR = ESC + "7"
ERASE_INPUT = ESC + "8" + ESC + "[J"
HISTORY_SIZE = 200
QUIT_COMMANDS = ("/quit", "/q")


def terminal_size():
    try:
        size = os.get_terminal_size(1)
        return max(2, size.columns), max(2, size.lines)
    except OSError:
        return 80, 24


class Telnet:
    def __init__(self, sock):
        self.sock = sock
        self.state = 0
        self.cmd = 0
        self.sb = []
        self.local = {}
        self.remote = {}
        self.naws = False
        self.name = "XTERM-256COLOR"

    def send(self, data):
        try:
            self.sock.sendall(data)
        except OSError:
            pass

    def reply(self, cmd, opt):
        self.send(bytes([IAC, cmd, opt]))

    def sub(self, opt, payload):
        self.send(bytes([IAC, SB, opt]) + bytes(payload) + bytes([IAC, SE]))

    def send_naws(self):
        w, h = terminal_size()
        self.send(bytes([IAC, SB, NAWS, (w >> 8) & 255, w & 255,
                         (h >> 8) & 255, h & 255, IAC, SE]))

    def negotiate(self, cmd, opt):
        if cmd == DO:
            if self.local.get(opt):
                return
            if opt in (NAWS, TTYPE, SGA, CHARSET):
                self.local[opt] = True
                self.reply(WILL, opt)
                if opt == NAWS:
                    self.naws = True
                    self.send_naws()
            else:
                self.reply(WONT, opt)
        elif cmd == WILL:
            if self.remote.get(opt):
                return
            if opt in (ECHO, SGA, CHARSET):
                self.remote[opt] = True
                self.reply(DO, opt)
                if opt == CHARSET:
                    self.sub(CHARSET, [CHARSET_REQUEST] + list(b"UTF-8"))
            else:
                self.reply(DONT, opt)
        elif cmd == WONT:
            self.remote[opt] = False
        elif cmd == DONT:
            self.local[opt] = False
            if opt == NAWS:
                self.naws = False

    def subneg(self, payload):
        if len(payload) < 2:
            return
        opt = payload[0]
        body = payload[1:]
        if opt == TTYPE and body and body[0] == TTYPE_SEND:
            self.sub(TTYPE, [TTYPE_IS] + list(self.name.encode("ascii", "ignore")))
        elif opt == CHARSET and body and body[0] == CHARSET_REQUEST:
            text = bytes(body[1:]).decode("ascii", "ignore")
            offered = [x for x in text.replace(chr(0), ";").split(";") if x]
            ok = any(x.upper().replace("-", "").replace("_", "") == "UTF8" for x in offered)
            if ok:
                self.sub(CHARSET, [CHARSET_ACCEPTED] + list(b"UTF-8"))
            else:
                self.sub(CHARSET, [CHARSET_REJECTED] + list(b"UTF-8"))

    def feed(self, data):
        out = bytearray()
        for b in data:
            if self.state == 0:
                if b == IAC:
                    self.state = 1
                else:
                    out.append(b)
            elif self.state == 1:
                if b == IAC:
                    out.append(255)
                    self.state = 0
                elif b in (DO, DONT, WILL, WONT):
                    self.cmd = b
                    self.state = 2
                elif b == SB:
                    self.sb = []
                    self.state = 3
                else:
                    self.state = 0
            elif self.state == 2:
                self.negotiate(self.cmd, b)
                self.state = 0
            elif self.state == 3:
                if b == IAC:
                    self.state = 4
                else:
                    self.sb.append(b)
            elif self.state == 4:
                if b == SE:
                    self.subneg(self.sb)
                    self.sb = []
                    self.state = 0
                elif b == IAC:
                    self.sb.append(255)
                    self.state = 3
                else:
                    self.state = 3
        return bytes(out)


def escape_iac(data):
    return data.replace(bytes([IAC]), bytes([IAC, IAC]))


def split_tail(data):
    # Hold back an unfinished escape sequence or UTF-8 character at the end of
    # a chunk, so the input line is never drawn in the middle of one.
    i = data.rfind(27)
    if i >= 0 and len(data) - i <= 256:
        tail = data[i + 1:]
        if not tail:
            return data[:i], data[i:]
        if tail[0] == 91 and not any(64 <= b <= 126 for b in tail[1:]):
            return data[:i], data[i:]
        if tail[0] == 93 and BEL.encode() not in tail and len(tail) < 256:
            return data[:i], data[i:]
    k = len(data) - 1
    while k >= 0 and len(data) - k < 4 and (data[k] & 0xC0) == 0x80:
        k -= 1
    if k >= 0 and data[k] >= 0xC0:
        lead = data[k]
        need = 2 if lead < 0xE0 else 3 if lead < 0xF0 else 4
        if len(data) - k < need:
            return data[:k], data[k:]
    return data, b""


class LineEditor:
    # Local line editing: the MUD gets whole lines, the user sees what they
    # type. The input is drawn after the MUD's output (usually its prompt) and
    # erased and redrawn around every chunk the MUD sends.

    def __init__(self):
        self.buf = ""
        self.history = []
        self.hist_pos = 0
        self.draft = ""
        self.drawn = False
        self.after_cr = False
        self.esc = 0
        self.seq = ""
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def erase(self):
        if not self.drawn:
            return ""
        self.drawn = False
        return ERASE_INPUT

    def draw(self, hidden):
        if hidden or not self.buf:
            return ""
        self.drawn = True
        return SAVE_CURSOR + self.buf

    def commit(self, hidden):
        line = self.buf
        screen = self.erase()
        if not hidden:
            screen += line + NEWLINE
            if line and (not self.history or self.history[-1] != line):
                self.history.append(line)
                del self.history[:-HISTORY_SIZE]
        self.buf = ""
        self.draft = ""
        self.hist_pos = len(self.history)
        return screen, escape_iac(line.encode("utf-8")) + CRLF

    def browse(self, key):
        if key == "A" and self.hist_pos > 0:
            if self.hist_pos == len(self.history):
                self.draft = self.buf
            self.hist_pos -= 1
            self.buf = self.history[self.hist_pos]
        elif key == "B" and self.hist_pos < len(self.history):
            self.hist_pos += 1
            if self.hist_pos == len(self.history):
                self.buf = self.draft
            else:
                self.buf = self.history[self.hist_pos]

    def feed(self, data, hidden):
        # Returns (text for the screen, bytes for the MUD, quit).
        screen = []
        sends = []
        before = self.buf
        for ch in self.decoder.decode(data):
            o = ord(ch)
            if self.esc == 1:
                self.esc = 2 if ch in "[O" else 0
                self.seq = ""
                continue
            if self.esc == 2:
                if 64 <= o <= 126:
                    self.esc = 0
                    if not hidden:
                        self.browse(ch)
                elif len(self.seq) < 16:
                    self.seq += ch
                else:
                    self.esc = 0
                continue
            if o == 27:
                self.esc = 1
                continue
            if o == LF and self.after_cr:
                self.after_cr = False
                continue
            self.after_cr = o == CR
            if o == CTRL_RIGHT_BRACKET:
                return "".join(screen) + self.erase(), b"".join(sends), True
            if o in (CR, LF):
                if not hidden and self.buf.strip().lower() in QUIT_COMMANDS:
                    screen.append(self.erase())
                    return "".join(screen), b"".join(sends), True
                shown, line = self.commit(hidden)
                screen.append(shown)
                sends.append(line)
                before = ""
            elif o in (BS, DEL):
                self.buf = self.buf[:-1]
            elif o in (CTRL_C, CTRL_U):
                self.buf = ""
            elif o == CTRL_W:
                self.buf = self.buf.rstrip(" ")
                self.buf = self.buf[:self.buf.rfind(" ") + 1]
            elif o >= 32:
                self.buf += ch
        if self.buf != before or not self.drawn:
            screen.append(self.erase())
            screen.append(self.draw(hidden))
        return "".join(screen), b"".join(sends), False

    def around(self, output, hidden):
        # Put MUD output on screen without mixing it into the input line.
        return self.erase().encode() + output + self.draw(hidden).encode()


def run(host, port, tls):
    try:
        sock = socket.create_connection((host, port), timeout=20)
        if tls:
            context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=host)
        sock.setblocking(True)
    except Exception as exc:
        sys.stdout.write("TinTito: " + str(exc) + chr(10))
        sys.stdout.flush()
        return 1

    fd = sys.stdin.fileno()
    old = None
    try:
        old = termios.tcgetattr(fd)
        tty.setraw(fd)
        telnet = Telnet(sock)
        resized = [False]

        def on_winch(signum, frame):
            resized[0] = True

        signal.signal(signal.SIGWINCH, on_winch)
        sys.stdout.buffer.write((ESC + "]0;TinTito" + BEL).encode())
        sys.stdout.buffer.flush()
        editor = LineEditor()
        pending = b""
        out = sys.stdout.buffer
        while True:
            if resized[0]:
                resized[0] = False
                if telnet.naws:
                    telnet.send_naws()
            hidden = bool(telnet.remote.get(ECHO))
            try:
                ready, _, _ = select.select([sock, fd], [], [], 0.05 if pending else 1.0)
            except InterruptedError:
                continue
            if pending and sock not in ready:
                out.write(editor.around(pending, hidden))
                out.flush()
                pending = b""
            if fd in ready:
                try:
                    data = os.read(fd, 4096)
                except OSError:
                    data = b""
                if not data:
                    break
                screen, outgoing, quit = editor.feed(data, hidden)
                if screen:
                    out.write(screen.encode())
                    out.flush()
                if outgoing:
                    try:
                        sock.sendall(outgoing)
                    except OSError:
                        break
                if quit:
                    break
            if sock in ready:
                try:
                    data = sock.recv(65536)
                except OSError:
                    data = b""
                if not data:
                    break
                ready_out, pending = split_tail(pending + telnet.feed(data))
                if ready_out:
                    out.write(editor.around(ready_out, bool(telnet.remote.get(ECHO))))
                    out.flush()
    except KeyboardInterrupt:
        pass
    finally:
        if old is not None:
            try:
                termios.tcsetattr(fd, termios.TCSADRAIN, old)
            except Exception:
                pass
        try:
            sock.close()
        except Exception:
            pass
    sys.stdout.write(chr(13) + chr(10) + "[TinTito] disconnected" + chr(13) + chr(10))
    sys.stdout.flush()
    return 0


def main():
    if len(sys.argv) < 3:
        print("usage: tintito-tui.py host port [tls]")
        return 2
    host = sys.argv[1]
    try:
        port = int(sys.argv[2])
    except ValueError:
        print("TinTito: invalid port")
        return 2
    tls = len(sys.argv) > 3 and sys.argv[3] == "1"
    return run(host, port, tls)


if __name__ == "__main__":
    raise SystemExit(main())
