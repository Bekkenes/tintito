package io.github.bekkenes.tintito;

import android.os.Handler;
import android.os.Looper;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLSocketFactory;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * The `TinTitoNative` object the web UI sees (see public/transport.js).
 *
 * The page opens a socket with connect(), sends the same JSON messages it
 * would send the Bun bridge, and gets events back through
 * window.__tintitoNative.emit(). Each socket is one {@link TelnetSession}.
 */
final class NativeBridge {
  private static NativeBridge current;

  private final MainActivity activity;
  private final WebView webView;
  private final Handler main = new Handler(Looper.getMainLooper());
  private final Map<Integer, TelnetSession> sessions = new ConcurrentHashMap<>();
  private final Map<Integer, String> labels = new ConcurrentHashMap<>();

  NativeBridge(MainActivity activity, WebView webView) {
    this.activity = activity;
    this.webView = webView;
    current = this;
  }

  /** Close every connection, e.g. when the app is swiped away. */
  static void closeEverything() {
    NativeBridge bridge = current;
    if (bridge != null) bridge.closeAll();
  }

  @JavascriptInterface
  public String platform() {
    return "android";
  }

  @JavascriptInterface
  public void connect(int id, String hostIn, int port, boolean tls, int cols, int rows, String charset) {
    emit(id, "open", null, 0, null);
    String host = TelnetSession.cleanHost(hostIn);
    if (host == null || port < 1 || port > 65535) {
      emit(id, "text", "{\"type\":\"status\",\"state\":\"error\",\"message\":\"Enter a valid host and port.\"}", 0, null);
      emit(id, "close", null, 1000, "invalid address");
      return;
    }
    boolean utf8 = charset == null || charset.equalsIgnoreCase("utf-8");
    TelnetSession session = new TelnetSession(host, port, tls, cols, rows, utf8,
        (SSLSocketFactory) SSLSocketFactory.getDefault(),
        HttpsURLConnection.getDefaultHostnameVerifier(),
        new TelnetSession.Listener() {
          @Override
          public void onStatus(String json) {
            emit(id, "text", json, 0, null);
          }

          @Override
          public void onData(byte[] data) {
            emit(id, "data", Base64.encodeToString(data, Base64.NO_WRAP), 0, null);
          }

          @Override
          public void onClosed() {
            sessions.remove(id);
            labels.remove(id);
            emit(id, "close", null, 1000, "");
            updateService();
          }
        });
    sessions.put(id, session);
    labels.put(id, host + ":" + port);
    updateService();
    main.post(activity::askForNotificationsOnce);
    session.start();
  }

  @JavascriptInterface
  public void send(int id, String json) {
    TelnetSession session = sessions.get(id);
    if (session == null || json == null || json.length() > 16 * 1024) return;
    try {
      JSONObject msg = new JSONObject(json);
      String type = msg.optString("type");
      switch (type) {
        case "input":
          if (msg.has("b64")) session.input(Base64.decode(msg.optString("b64"), Base64.DEFAULT));
          else session.input(msg.optString("data"));
          break;
        case "raw":
          session.raw(msg.optString("data"));
          break;
        case "resize":
          session.resize(msg.optInt("cols", 80), msg.optInt("rows", 24));
          break;
        case "ping":
          emit(id, "text", "{\"type\":\"pong\",\"ts\":" + System.currentTimeMillis() + "}", 0, null);
          break;
        default:
          break;
      }
    } catch (JSONException | IllegalArgumentException ignored) {
      // not a message we know
    }
  }

  @JavascriptInterface
  public void close(int id) {
    TelnetSession session = sessions.remove(id);
    labels.remove(id);
    if (session != null) session.close();
    updateService();
  }

  void closeAll() {
    List<TelnetSession> all = new ArrayList<>(sessions.values());
    sessions.clear();
    labels.clear();
    for (TelnetSession s : all) s.close();
    updateService();
  }

  /** Match the notification to the open connections. */
  void updateService() {
    main.post(() -> {
      String label = null;
      for (String l : labels.values()) {
        label = l;
        break;
      }
      ConnectionService.update(activity.getApplicationContext(), label);
    });
  }

  private void emit(int id, String kind, String payload, int code, String reason) {
    StringBuilder js = new StringBuilder(64 + (payload == null ? 0 : payload.length()));
    js.append("window.__tintitoNative&&window.__tintitoNative.emit(").append(id).append(",'")
        .append(kind).append("',")
        .append(payload == null ? "null" : TelnetSession.quote(payload)).append(',')
        .append(code).append(',')
        .append(reason == null ? "null" : TelnetSession.quote(reason)).append(')');
    final String script = js.toString();
    main.post(() -> webView.evaluateJavascript(script, null));
  }
}
