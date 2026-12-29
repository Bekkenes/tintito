package io.github.bekkenes.tintito;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import javax.net.ssl.SSLSocketFactory;
import org.junit.Test;

/** A real socket round trip against a tiny mock MUD on loopback. */
public class TelnetSessionTest {
  private static final class Recorder implements TelnetSession.Listener {
    final List<String> statuses = new CopyOnWriteArrayList<>();
    final ByteArrayOutputStream data = new ByteArrayOutputStream();
    final CountDownLatch connected = new CountDownLatch(1);
    final CountDownLatch gotText = new CountDownLatch(1);
    final CountDownLatch closed = new CountDownLatch(1);

    @Override
    public void onStatus(String json) {
      statuses.add(json);
      if (json.contains("\"state\":\"connected\"")) connected.countDown();
    }

    @Override
    public synchronized void onData(byte[] bytes) {
      data.write(bytes, 0, bytes.length);
      if (new String(data.toByteArray(), StandardCharsets.UTF_8).contains("Tito")) gotText.countDown();
    }

    @Override
    public void onClosed() {
      closed.countDown();
    }

    synchronized String text() {
      return new String(data.toByteArray(), StandardCharsets.UTF_8);
    }
  }

  private static byte[] readExactly(InputStream in, int n) throws Exception {
    byte[] buf = new byte[n];
    int off = 0;
    while (off < n) {
      int r = in.read(buf, off, n - off);
      if (r < 0) throw new AssertionError("EOF after " + off + " bytes");
      off += r;
    }
    return buf;
  }

  @Test
  public void negotiatesRelaysAndSendsInput() throws Exception {
    try (ServerSocket server = new ServerSocket(0, 1, InetAddress.getLoopbackAddress())) {
      Recorder rec = new Recorder();
      TelnetSession session = new TelnetSession("127.0.0.1", server.getLocalPort(), false,
          100, 30, true, (SSLSocketFactory) SSLSocketFactory.getDefault(), null, rec);
      session.start();

      try (Socket mud = server.accept()) {
        mud.setSoTimeout(5000);
        OutputStream out = mud.getOutputStream();
        InputStream in = mud.getInputStream();
        assertTrue(rec.connected.await(5, TimeUnit.SECONDS));

        out.write(new byte[] {(byte) 255, (byte) 253, 31});
        out.write("Hello \u001b[33mTito\u001b[0m\r\n".getBytes(StandardCharsets.UTF_8));
        out.flush();

        byte[] will = readExactly(in, 3);
        assertArrayEquals(new byte[] {(byte) 255, (byte) 251, 31}, will);
        byte[] naws = readExactly(in, 9);
        assertArrayEquals(new byte[] {(byte) 255, (byte) 250, 31, 0, 100, 0, 30, (byte) 255, (byte) 240}, naws);

        assertTrue(rec.gotText.await(5, TimeUnit.SECONDS));
        assertEquals("Hello \u001b[33mTito\u001b[0m\r\n", rec.text());

        session.input("pet tito");
        assertEquals("pet tito\r\n", new String(readExactly(in, 10), StandardCharsets.UTF_8));

        session.input(new byte[] {'c', 'a', 'f', (byte) 0xe9, (byte) 0xff});
        assertArrayEquals(new byte[] {'c', 'a', 'f', (byte) 0xe9, (byte) 0xff, (byte) 0xff, '\r', '\n'},
            readExactly(in, 8));

        out.write(new byte[] {(byte) 255, (byte) 251, 1});
        out.flush();
        assertArrayEquals(new byte[] {(byte) 255, (byte) 253, 1}, readExactly(in, 3));
        out.write(new byte[] {(byte) 255, (byte) 252, 1});
        out.flush();

        session.resize(120, 40);
        assertArrayEquals(new byte[] {(byte) 255, (byte) 250, 31, 0, 120, 0, 40, (byte) 255, (byte) 240},
            readExactly(in, 9));
      }

      assertTrue(rec.closed.await(5, TimeUnit.SECONDS));
      String last = rec.statuses.get(rec.statuses.size() - 1);
      assertTrue(last, last.contains("\"state\":\"closed\""));
      assertTrue(rec.statuses.contains("{\"type\":\"echo\",\"server\":true}"));
      assertTrue(rec.statuses.contains("{\"type\":\"echo\",\"server\":false}"));
      assertTrue(rec.statuses.get(0).contains("\"state\":\"connecting\""));
    }
  }

  @Test
  public void reportsConnectionRefused() throws Exception {
    int port;
    try (ServerSocket probe = new ServerSocket(0, 1, InetAddress.getLoopbackAddress())) {
      port = probe.getLocalPort();
    }
    Recorder rec = new Recorder();
    new TelnetSession("127.0.0.1", port, false, 80, 24, true,
        (SSLSocketFactory) SSLSocketFactory.getDefault(), null, rec).start();
    assertTrue(rec.closed.await(5, TimeUnit.SECONDS));
    String last = rec.statuses.get(rec.statuses.size() - 1);
    assertTrue(last, last.contains("\"state\":\"error\""));
  }

  @Test
  public void cleansHosts() {
    assertEquals("aardwolf.org", TelnetSession.cleanHost("  aardwolf.org "));
    assertEquals("::1", TelnetSession.cleanHost("[::1]"));
    assertNull(TelnetSession.cleanHost(""));
    assertNull(TelnetSession.cleanHost("evil.org/path"));
    assertNull(TelnetSession.cleanHost("user@host"));
  }

  @Test
  public void quotesJson() {
    assertEquals("\"a\\\"b\\\\c\\u000a\"", TelnetSession.quote("a\"b\\c\n"));
  }
}
