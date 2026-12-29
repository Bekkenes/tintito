package io.github.bekkenes.tintito;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Minimal TELNET client-side filter, a port of server/telnet.js.
 *
 * Strips IAC verbs from the server stream and answers the options a MUD
 * actually cares about: NAWS, TTYPE, CHARSET, ECHO, SGA. Everything else
 * (MCCP, MXP, GMCP, MSDP, ...) is declined so servers send plain text.
 * Pure Java with no Android dependencies, so it is unit-tested on the JVM.
 */
public final class TelnetFilter {
  public static final int IAC = 255;
  public static final int DONT = 254;
  public static final int DO = 253;
  public static final int WONT = 252;
  public static final int WILL = 251;
  public static final int SB = 250;
  public static final int SE = 240;

  public static final int OPT_ECHO = 1;
  public static final int OPT_SGA = 3;
  public static final int OPT_TTYPE = 24;
  public static final int OPT_NAWS = 31;
  public static final int OPT_CHARSET = 42;

  private static final int TTYPE_IS = 0;
  private static final int TTYPE_SEND = 1;
  private static final int CHARSET_REQUEST = 1;
  private static final int CHARSET_ACCEPTED = 2;
  private static final int CHARSET_REJECTED = 3;
  private static final int MAX_SUBNEG = 8192;

  private enum State { DATA, IAC, OPT, SB, SB_IAC }

  /** Result of feeding bytes: terminal data, plus replies to write back. */
  public static final class Result {
    public final byte[] data;
    public final List<byte[]> replies;

    Result(byte[] data, List<byte[]> replies) {
      this.data = data;
      this.replies = replies;
    }
  }

  private final String terminalType;
  private final boolean charsetEnabled;
  private final Map<Integer, Boolean> local = new HashMap<>();
  private final Map<Integer, Boolean> remote = new HashMap<>();
  private final ByteArrayOutputStream sb = new ByteArrayOutputStream();
  private State state = State.DATA;
  private int cmd;
  private int cols;
  private int rows;
  private boolean naws;
  private boolean charsetAgreed;
  private List<byte[]> replies = new ArrayList<>();

  /**
   * @param charsetEnabled negotiate UTF-8 via CHARSET; off for legacy
   *     encodings like CP437 so the MUD is not asked for UTF-8.
   */
  public TelnetFilter(int cols, int rows, String terminalType, boolean charsetEnabled) {
    setSize(cols, rows);
    String type = terminalType == null || terminalType.isEmpty() ? "XTERM-256COLOR" : terminalType;
    this.terminalType = type.length() > 40 ? type.substring(0, 40) : type;
    this.charsetEnabled = charsetEnabled;
  }

  public int cols() {
    return cols;
  }

  public int rows() {
    return rows;
  }

  public boolean charsetAgreed() {
    return charsetAgreed;
  }

  /** True while the server echoes input itself, as MUDs do for passwords. */
  public synchronized boolean serverEcho() {
    return Boolean.TRUE.equals(remote.get(OPT_ECHO));
  }

  private void setSize(int c, int r) {
    cols = Math.max(2, Math.min(65535, c));
    rows = Math.max(2, Math.min(65535, r));
  }

  /** Update the window size; returns the NAWS message to send, if agreed. */
  public synchronized List<byte[]> resize(int c, int r) {
    setSize(c, r);
    List<byte[]> out = new ArrayList<>();
    if (naws) out.add(nawsSubneg());
    return out;
  }

  public synchronized Result feed(byte[] in, int offset, int length) {
    replies = new ArrayList<>();
    byte[] out = new byte[length];
    int outLen = 0;
    for (int i = offset; i < offset + length; i++) {
      int b = in[i] & 0xff;
      switch (state) {
        case DATA:
          if (b == IAC) state = State.IAC;
          else out[outLen++] = (byte) b;
          break;
        case IAC:
          if (b == IAC) {
            out[outLen++] = (byte) 0xff;
            state = State.DATA;
          } else if (b == DO || b == DONT || b == WILL || b == WONT) {
            cmd = b;
            state = State.OPT;
          } else if (b == SB) {
            sb.reset();
            state = State.SB;
          } else {
            state = State.DATA; // GA, NOP, DM, ...
          }
          break;
        case OPT:
          negotiate(cmd, b);
          state = State.DATA;
          break;
        case SB:
          if (b == IAC) state = State.SB_IAC;
          else if (sb.size() < MAX_SUBNEG) sb.write(b);
          break;
        case SB_IAC:
          if (b == SE) {
            subnegotiate(sb.toByteArray());
            sb.reset();
            state = State.DATA;
          } else if (b == IAC) {
            if (sb.size() < MAX_SUBNEG) sb.write(0xff);
            state = State.SB;
          } else {
            state = State.SB;
          }
          break;
        default:
          state = State.DATA;
      }
    }
    byte[] data = new byte[outLen];
    System.arraycopy(out, 0, data, 0, outLen);
    return new Result(data, replies);
  }

  public Result feed(byte[] in) {
    return feed(in, 0, in.length);
  }

  private void reply(int c, int opt) {
    replies.add(new byte[] {(byte) IAC, (byte) c, (byte) opt});
  }

  private void negotiate(int c, int opt) {
    if (c == DO) {
      if (Boolean.TRUE.equals(local.get(opt))) return;
      boolean allowed = opt == OPT_NAWS || opt == OPT_TTYPE || opt == OPT_SGA
          || (opt == OPT_CHARSET && charsetEnabled);
      if (!allowed) {
        reply(WONT, opt);
        return;
      }
      local.put(opt, true);
      reply(WILL, opt);
      if (opt == OPT_NAWS) {
        naws = true;
        replies.add(nawsSubneg());
      } else if (opt == OPT_CHARSET) {
        charsetAgreed = true;
      }
    } else if (c == WILL) {
      if (Boolean.TRUE.equals(remote.get(opt))) return;
      boolean allowed = opt == OPT_ECHO || opt == OPT_SGA
          || (opt == OPT_CHARSET && charsetEnabled);
      if (!allowed) {
        reply(DONT, opt);
        return;
      }
      remote.put(opt, true);
      reply(DO, opt);
      if (opt == OPT_CHARSET) {
        charsetAgreed = true;
        // RFC 2066: the client asks for its preferred encoding.
        replies.add(subneg(OPT_CHARSET, concat(new byte[] {CHARSET_REQUEST}, ascii("UTF-8"))));
      }
    } else if (c == WONT) {
      remote.put(opt, false);
    } else if (c == DONT) {
      local.put(opt, false);
      if (opt == OPT_NAWS) naws = false;
    }
  }

  private void subnegotiate(byte[] payload) {
    if (payload.length < 2) return;
    int option = payload[0] & 0xff;
    int sub = payload[1] & 0xff;
    if (option == OPT_TTYPE) {
      if (sub == TTYPE_SEND) {
        replies.add(subneg(OPT_TTYPE, concat(new byte[] {TTYPE_IS}, ascii(terminalType))));
      }
    } else if (option == OPT_CHARSET && charsetEnabled) {
      if (sub == CHARSET_REQUEST) {
        String offered = new String(payload, 2, payload.length - 2, StandardCharsets.ISO_8859_1);
        boolean hasUtf8 = false;
        for (String name : offered.split("[;\\u0000 ]+")) {
          if (name.matches("(?i)utf-?8")) hasUtf8 = true;
        }
        int verdict = hasUtf8 ? CHARSET_ACCEPTED : CHARSET_REJECTED;
        replies.add(subneg(OPT_CHARSET, concat(new byte[] {(byte) verdict}, ascii("UTF-8"))));
      }
    }
  }

  private byte[] nawsSubneg() {
    return subneg(OPT_NAWS, new byte[] {
      (byte) ((cols >> 8) & 255), (byte) (cols & 255),
      (byte) ((rows >> 8) & 255), (byte) (rows & 255),
    });
  }

  static byte[] subneg(int option, byte[] payload) {
    // NAWS sizes of 255 must be doubled inside a subnegotiation (RFC 1073).
    ByteArrayOutputStream out = new ByteArrayOutputStream(payload.length + 6);
    out.write(IAC);
    out.write(SB);
    out.write(option);
    for (byte b : payload) {
      out.write(b);
      if ((b & 0xff) == IAC) out.write(IAC);
    }
    out.write(IAC);
    out.write(SE);
    return out.toByteArray();
  }

  private static byte[] ascii(String text) {
    byte[] out = new byte[text.length()];
    for (int i = 0; i < text.length(); i++) {
      char ch = text.charAt(i);
      out[i] = (byte) (ch >= 0x20 && ch <= 0x7e ? ch : '?');
    }
    return out;
  }

  private static byte[] concat(byte[] a, byte[] b) {
    byte[] out = new byte[a.length + b.length];
    System.arraycopy(a, 0, out, 0, a.length);
    System.arraycopy(b, 0, out, a.length, b.length);
    return out;
  }

  /** Encode user input as UTF-8, escaping IAC bytes as RFC 854 requires. */
  public static byte[] encodeInput(String text) {
    return escapeIac(text.getBytes(StandardCharsets.UTF_8));
  }

  /** Double every IAC byte, so 0xFF (ÿ in Windows-1252) stays data. */
  static byte[] escapeIac(byte[] raw) {
    int extra = 0;
    for (byte b : raw) if ((b & 0xff) == IAC) extra++;
    if (extra == 0) return raw;
    byte[] out = new byte[raw.length + extra];
    int j = 0;
    for (byte b : raw) {
      out[j++] = b;
      if ((b & 0xff) == IAC) out[j++] = (byte) IAC;
    }
    return out;
  }
}
