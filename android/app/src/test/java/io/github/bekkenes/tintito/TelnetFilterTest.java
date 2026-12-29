package io.github.bekkenes.tintito;

import static io.github.bekkenes.tintito.TelnetFilter.DO;
import static io.github.bekkenes.tintito.TelnetFilter.DONT;
import static io.github.bekkenes.tintito.TelnetFilter.IAC;
import static io.github.bekkenes.tintito.TelnetFilter.SB;
import static io.github.bekkenes.tintito.TelnetFilter.SE;
import static io.github.bekkenes.tintito.TelnetFilter.WILL;
import static io.github.bekkenes.tintito.TelnetFilter.WONT;
import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.List;
import org.junit.Test;

/** Mirrors test/telnet.test.js so both telnet filters behave the same. */
public class TelnetFilterTest {
  private static final int NAWS = 31;
  private static final int TTYPE = 24;
  private static final int ECHO = 1;
  private static final int SGA = 3;
  private static final int LINEMODE = 34;
  private static final int CHARSET = 42;
  private static final int GMCP = 201;
  private static final int MCCP = 86;

  private static byte[] u8(Object... parts) {
    ByteArrayOutputStream out = new ByteArrayOutputStream();
    for (Object p : parts) {
      if (p instanceof Integer) out.write((Integer) p);
      else {
        byte[] b = ((String) p).getBytes(StandardCharsets.UTF_8);
        out.write(b, 0, b.length);
      }
    }
    return out.toByteArray();
  }

  private static boolean has(List<byte[]> replies, byte[] seq) {
    for (byte[] a : replies) {
      outer:
      for (int i = 0; i <= a.length - seq.length; i++) {
        for (int j = 0; j < seq.length; j++) if (a[i + j] != seq[j]) continue outer;
        return true;
      }
    }
    return false;
  }

  private static TelnetFilter filter() {
    return new TelnetFilter(80, 24, "XTERM-256COLOR", true);
  }

  @Test
  public void passesPlainDataAndStripsIacVerbs() {
    TelnetFilter.Result r = filter().feed(u8(65, IAC, 249, 66, IAC, IAC, 67));
    assertArrayEquals(u8(65, 66, 255, 67), r.data);
    assertEquals(0, r.replies.size());
  }

  @Test
  public void answersDoNawsWithSize() {
    TelnetFilter f = new TelnetFilter(90, 30, "XTERM-256COLOR", true);
    TelnetFilter.Result r = f.feed(u8(IAC, DO, NAWS));
    assertEquals(2, r.replies.size());
    assertArrayEquals(u8(IAC, WILL, NAWS), r.replies.get(0));
    assertTrue(has(r.replies, u8(IAC, SB, NAWS, 0, 90, 0, 30, IAC, SE)));
  }

  @Test
  public void resizeSendsNawsOnlyAfterNegotiation() {
    TelnetFilter f = filter();
    assertEquals(0, f.resize(100, 40).size());
    f.feed(u8(IAC, DO, NAWS));
    assertTrue(has(f.resize(100, 40), u8(IAC, SB, NAWS, 0, 100, 0, 40, IAC, SE)));
  }

  @Test
  public void nawsEscapesA255Size() {
    TelnetFilter f = new TelnetFilter(255, 30, "XTERM-256COLOR", true);
    TelnetFilter.Result r = f.feed(u8(IAC, DO, NAWS));
    assertTrue(has(r.replies, u8(IAC, SB, NAWS, 0, 255, 255, 0, 30, IAC, SE)));
  }

  @Test
  public void answersTtypeSend() {
    TelnetFilter f = filter();
    TelnetFilter.Result r = f.feed(u8(IAC, DO, TTYPE));
    assertArrayEquals(u8(IAC, WILL, TTYPE), r.replies.get(0));
    r = f.feed(u8(IAC, SB, TTYPE, 1, IAC, SE));
    assertTrue(has(r.replies, u8(IAC, SB, TTYPE, 0, "XTERM-256COLOR", IAC, SE)));
  }

  @Test
  public void acceptsEchoAndSga() {
    TelnetFilter f = filter();
    assertArrayEquals(u8(IAC, DO, ECHO), f.feed(u8(IAC, WILL, ECHO)).replies.get(0));
    assertArrayEquals(u8(IAC, DO, SGA), f.feed(u8(IAC, WILL, SGA)).replies.get(0));
  }

  @Test
  public void reportsWhenTheServerTakesOverEchoing() {
    TelnetFilter f = filter();
    assertFalse(f.serverEcho());
    f.feed(u8(IAC, WILL, ECHO));
    assertTrue(f.serverEcho());
    f.feed(u8(IAC, WONT, ECHO));
    assertFalse(f.serverEcho());
  }

  @Test
  public void refusesUnsupportedOptions() {
    TelnetFilter f = filter();
    assertArrayEquals(u8(IAC, WONT, LINEMODE), f.feed(u8(IAC, DO, LINEMODE)).replies.get(0));
    assertArrayEquals(u8(IAC, DONT, GMCP), f.feed(u8(IAC, WILL, GMCP)).replies.get(0));
    assertArrayEquals(u8(IAC, WONT, MCCP), f.feed(u8(IAC, DO, MCCP)).replies.get(0));
  }

  @Test
  public void charsetRequestChoosesUtf8() {
    TelnetFilter f = filter();
    f.feed(u8(IAC, DO, CHARSET));
    TelnetFilter.Result r = f.feed(u8(IAC, SB, CHARSET, 1, "UTF-8;ISO-8859-1", IAC, SE));
    assertTrue(has(r.replies, u8(IAC, SB, CHARSET, 2, "UTF-8", IAC, SE)));
  }

  @Test
  public void willCharsetRequestsUtf8() {
    TelnetFilter.Result r = filter().feed(u8(IAC, WILL, CHARSET));
    assertArrayEquals(u8(IAC, DO, CHARSET), r.replies.get(0));
    assertTrue(has(r.replies, u8(IAC, SB, CHARSET, 1, "UTF-8", IAC, SE)));
  }

  @Test
  public void doesNotReanswerRepeatedDo() {
    TelnetFilter f = filter();
    f.feed(u8(IAC, DO, NAWS));
    assertEquals(0, f.feed(u8(IAC, DO, NAWS)).replies.size());
  }

  @Test
  public void verbsSplitAcrossReadsAreHandled() {
    TelnetFilter f = filter();
    TelnetFilter.Result a = f.feed(u8(65, IAC));
    TelnetFilter.Result b = f.feed(u8(DO, NAWS, 66));
    assertArrayEquals(u8(65), a.data);
    assertArrayEquals(u8(66), b.data);
    assertArrayEquals(u8(IAC, WILL, NAWS), b.replies.get(0));
  }

  @Test
  public void preservesAnsiAndUtf8() {
    byte[] in = u8("\u001b[31mTito ♥\u001b[0m");
    assertArrayEquals(in, filter().feed(in).data);
  }

  @Test
  public void encodesInputAsUtf8() {
    assertArrayEquals(u8(97, 195, 191, 98), TelnetFilter.encodeInput("aÿb"));
  }

  @Test
  public void nonUtf8ClientDeclinesCharset() {
    TelnetFilter f = new TelnetFilter(80, 24, "XTERM-256COLOR", false);
    assertArrayEquals(u8(IAC, WONT, CHARSET), f.feed(u8(IAC, DO, CHARSET)).replies.get(0));
    assertArrayEquals(u8(IAC, DONT, CHARSET), f.feed(u8(IAC, WILL, CHARSET)).replies.get(0));
  }
}
