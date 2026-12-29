package io.github.bekkenes.tintito;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Pattern;
import javax.net.ssl.HostnameVerifier;
import javax.net.ssl.SNIHostName;
import javax.net.ssl.SSLHandshakeException;
import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/**
 * One direct telnet (or telnet over TLS) connection to a MUD.
 *
 * This replaces the Bun bridge for native shells: it reports the same
 * status messages the bridge sends over its WebSocket, and passes filtered
 * terminal bytes to a listener. Pure Java, so it is tested on the JVM.
 */
public final class TelnetSession {
  /** Callbacks arrive on the session's own threads. */
  public interface Listener {
    /** A status or echo message, the same JSON the bridge sends. */
    void onStatus(String json);

    /** Terminal bytes with telnet commands removed. */
    void onData(byte[] data);

    /** The session is over; no more callbacks follow. */
    void onClosed();
  }

  static final int CONNECT_TIMEOUT_MS = 12000;
  private static final Pattern IP_LITERAL = Pattern.compile("^[0-9.]+$|:");

  private final String host;
  private final int port;
  private final boolean tls;
  private final SSLSocketFactory sslFactory;
  private final HostnameVerifier hostnameVerifier;
  private final Listener listener;
  private final TelnetFilter filter;
  private final ExecutorService writer = Executors.newSingleThreadExecutor();
  private final Object lock = new Object();
  private Socket socket;
  private OutputStream out;
  private boolean closed;
  private boolean connected;

  /**
   * @param hostnameVerifier extra certificate name check after the TLS
   *     handshake, or null to rely on endpoint identification alone.
   */
  public TelnetSession(String host, int port, boolean tls, int cols, int rows, boolean utf8,
      SSLSocketFactory sslFactory, HostnameVerifier hostnameVerifier, Listener listener) {
    this.host = host;
    this.port = port;
    this.tls = tls;
    this.sslFactory = sslFactory;
    this.hostnameVerifier = hostnameVerifier;
    this.listener = listener;
    this.filter = new TelnetFilter(clamp(cols, 20, 300, 80), clamp(rows, 8, 200, 24),
        "XTERM-256COLOR", utf8);
  }

  /** Trim and check a host name or address; null if it cannot be one. */
  public static String cleanHost(String input) {
    if (input == null) return null;
    String h = input.trim();
    if (h.startsWith("[") && h.endsWith("]")) h = h.substring(1, h.length() - 1);
    if (h.isEmpty() || h.length() > 253) return null;
    for (int i = 0; i < h.length(); i++) {
      char c = h.charAt(i);
      if (Character.isWhitespace(c) || c == '/' || c == '\\' || c == '@' || c == '?' || c == '#') {
        return null;
      }
    }
    return h;
  }

  static int clamp(int value, int min, int max, int fallback) {
    if (value <= 0) return fallback;
    return Math.max(min, Math.min(max, value));
  }

  public void start() {
    Thread t = new Thread(this::run, "tintito-" + host + ":" + port);
    t.setDaemon(true);
    t.start();
  }

  private void run() {
    status("connecting", null);
    Socket s = null;
    try {
      s = new Socket();
      synchronized (lock) {
        if (closed) return;
        socket = s;
      }
      s.connect(new InetSocketAddress(host, port), CONNECT_TIMEOUT_MS);
      s.setTcpNoDelay(true);
      s.setKeepAlive(true);
      if (tls) {
        SSLSocket ssl = (SSLSocket) sslFactory.createSocket(s, host, port, true);
        SSLParameters params = ssl.getSSLParameters();
        params.setEndpointIdentificationAlgorithm("HTTPS");
        if (!IP_LITERAL.matcher(host).find()) {
          params.setServerNames(Collections.singletonList(new SNIHostName(host)));
        }
        ssl.setSSLParameters(params);
        ssl.setSoTimeout(CONNECT_TIMEOUT_MS);
        ssl.startHandshake();
        ssl.setSoTimeout(0);
        if (hostnameVerifier != null && !hostnameVerifier.verify(host, ssl.getSession())) {
          throw new SSLHandshakeException("The certificate does not match " + host + ".");
        }
        s = ssl;
        synchronized (lock) {
          if (closed) return;
          socket = s;
        }
      }
      InputStream in = s.getInputStream();
      synchronized (lock) {
        if (closed) return;
        out = s.getOutputStream();
        connected = true;
      }
      status("connected", null);
      byte[] buf = new byte[16384];
      boolean echo = false;
      while (true) {
        int n = in.read(buf);
        if (n < 0) break;
        TelnetFilter.Result r = filter.feed(buf, 0, n);
        for (byte[] reply : r.replies) write(reply);
        if (filter.serverEcho() != echo) {
          echo = !echo;
          listener.onStatus("{\"type\":\"echo\",\"server\":" + echo + "}");
        }
        if (r.data.length > 0) listener.onData(r.data);
      }
      finish("closed", "The MUD closed the connection.");
    } catch (UnknownHostException e) {
      finish("error", "Could not resolve " + host + ".");
    } catch (SocketTimeoutException e) {
      finish("error", "Timed out connecting to " + host + ":" + port + ".");
    } catch (SSLHandshakeException e) {
      finish("error", "TLS failed: " + messageOf(e, "the certificate was not accepted."));
    } catch (IOException | RuntimeException e) {
      boolean wasConnected;
      synchronized (lock) {
        wasConnected = connected;
      }
      if (wasConnected) finish("closed", "The connection dropped: " + messageOf(e, "network error."));
      else finish("error", "Could not connect to " + host + ":" + port + ": " + messageOf(e, "network error."));
    }
  }

  private static String messageOf(Throwable e, String fallback) {
    String m = e.getMessage();
    return m == null || m.isEmpty() ? fallback : m;
  }

  /** A line the player typed; CRLF is added. */
  public void input(String text) {
    String line = text.length() > 4096 ? text.substring(0, 4096) : text;
    write(TelnetFilter.encodeInput(line + "\r\n"));
  }

  /** A line the UI has already encoded for a non-UTF-8 MUD; CRLF is added. */
  public void input(byte[] encoded) {
    byte[] line = Arrays.copyOf(encoded, Math.min(encoded.length, 4096) + 2);
    line[line.length - 2] = '\r';
    line[line.length - 1] = '\n';
    write(TelnetFilter.escapeIac(line));
  }

  /** Raw terminal replies such as device status reports. */
  public void raw(String text) {
    write(TelnetFilter.encodeInput(text.length() > 1024 ? text.substring(0, 1024) : text));
  }

  public void resize(int cols, int rows) {
    List<byte[]> msgs = filter.resize(clamp(cols, 20, 300, 80), clamp(rows, 8, 200, 24));
    for (byte[] m : msgs) write(m);
  }

  private void write(byte[] data) {
    final OutputStream o;
    synchronized (lock) {
      if (closed || out == null) return;
      o = out;
    }
    try {
      writer.execute(() -> {
        try {
          o.write(data);
          o.flush();
        } catch (IOException e) {
          finish("closed", "The connection dropped: " + messageOf(e, "write failed."));
        }
      });
    } catch (RuntimeException ignored) {
      // writer already shut down
    }
  }

  /** Close from the UI side; no status message is sent. */
  public void close() {
    Socket s;
    synchronized (lock) {
      if (closed) return;
      closed = true;
      s = socket;
    }
    shutdown(s);
  }

  public boolean isClosed() {
    synchronized (lock) {
      return closed;
    }
  }

  private void finish(String state, String message) {
    Socket s;
    synchronized (lock) {
      if (closed) return;
      closed = true;
      s = socket;
    }
    status(state, message);
    shutdown(s);
  }

  private void shutdown(Socket s) {
    writer.shutdown();
    if (s != null) {
      try {
        s.close();
      } catch (IOException ignored) {
        // already gone
      }
    }
    listener.onClosed();
  }

  private void status(String state, String message) {
    StringBuilder json = new StringBuilder("{\"type\":\"status\",\"state\":\"").append(state).append('"');
    json.append(",\"host\":").append(quote(host)).append(",\"port\":").append(port);
    json.append(",\"tls\":").append(tls);
    if (message != null) json.append(",\"message\":").append(quote(message));
    json.append('}');
    listener.onStatus(json.toString());
  }

  static String quote(String s) {
    StringBuilder b = new StringBuilder("\"");
    for (int i = 0; i < s.length(); i++) {
      char c = s.charAt(i);
      if (c == '"' || c == '\\') b.append('\\').append(c);
      else if (c < 0x20 || c == 0x2028 || c == 0x2029) b.append(String.format("\\u%04x", (int) c));
      else b.append(c);
    }
    return b.append('"').toString();
  }
}
