package io.github.bekkenes.tintito;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.window.OnBackInvokedDispatcher;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/**
 * Hosts the TinTito web UI (the same files as the PWA in public/) in a
 * WebView and gives it a native telnet transport.
 *
 * The files are packed as APK assets and served from a private https
 * origin, so localStorage, ES modules, and fonts behave as on the web.
 * Nothing is fetched from the network except the MUDs you connect to.
 */
public final class MainActivity extends Activity {
  static final String ORIGIN_HOST = "appassets.androidplatform.net";
  private static final String START_URL = "https://" + ORIGIN_HOST + "/index.html";
  private static final int BACKGROUND = 0xff0b1017;
  private static final String PREFS = "tintito";
  private static final String ASKED_NOTIFICATIONS = "askedNotifications";

  private static final String CSP =
      "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
          + "font-src 'self'; script-src 'self'; connect-src 'self'; "
          + "base-uri 'none'; form-action 'self'";

  private static final Map<String, String> MIME = new HashMap<>();

  static {
    MIME.put("html", "text/html");
    MIME.put("js", "text/javascript");
    MIME.put("mjs", "text/javascript");
    MIME.put("css", "text/css");
    MIME.put("json", "application/json");
    MIME.put("webmanifest", "application/manifest+json");
    MIME.put("svg", "image/svg+xml");
    MIME.put("png", "image/png");
    MIME.put("ico", "image/x-icon");
    MIME.put("woff2", "font/woff2");
    MIME.put("ttf", "font/ttf");
    MIME.put("txt", "text/plain");
  }

  private WebView webView;
  private NativeBridge bridge;

  @SuppressLint("SetJavaScriptEnabled")
  @Override
  protected void onCreate(Bundle savedInstanceState) {
    super.onCreate(savedInstanceState);

    FrameLayout root = new FrameLayout(this);
    root.setBackgroundColor(BACKGROUND);
    webView = new WebView(this);
    webView.setBackgroundColor(BACKGROUND);
    root.addView(webView, new FrameLayout.LayoutParams(
        ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
    setContentView(root);
    applyInsets(root);

    if ((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
      WebView.setWebContentsDebuggingEnabled(true);
    }

    WebSettings s = webView.getSettings();
    s.setJavaScriptEnabled(true);
    s.setDomStorageEnabled(true);
    s.setAllowFileAccess(false);
    s.setAllowContentAccess(false);
    s.setGeolocationEnabled(false);
    s.setSupportMultipleWindows(false);
    s.setSupportZoom(false);
    s.setTextZoom(100); // TinTito has its own text size setting
    s.setMediaPlaybackRequiresUserGesture(false); // the bell
    s.setCacheMode(WebSettings.LOAD_NO_CACHE);

    webView.setWebViewClient(new AssetClient());
    bridge = new NativeBridge(this, webView);
    webView.addJavascriptInterface(bridge, "TinTitoNative");

    if (Build.VERSION.SDK_INT >= 33) {
      getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
          OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
    }

    webView.loadUrl(START_URL);
  }

  /** Keep the page clear of the status bar, cutouts, and the keyboard. */
  @SuppressWarnings("deprecation")
  private void applyInsets(View root) {
    if (Build.VERSION.SDK_INT >= 30) {
      getWindow().setDecorFitsSystemWindows(false);
      root.setOnApplyWindowInsetsListener((v, insets) -> {
        Insets i = insets.getInsets(WindowInsets.Type.systemBars()
            | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
        v.setPadding(i.left, i.top, i.right, i.bottom);
        return WindowInsets.CONSUMED;
      });
    } else {
      getWindow().setStatusBarColor(BACKGROUND);
      getWindow().setNavigationBarColor(BACKGROUND);
      root.setFitsSystemWindows(true);
    }
  }

  // Only used below API 33; newer versions get handleBack() through the
  // OnBackInvokedDispatcher callback registered in onCreate().
  @Override
  @SuppressLint("GestureBackNavigation")
  @SuppressWarnings("deprecation")
  public void onBackPressed() {
    handleBack();
  }

  /**
   * Back closes an open dialog, or returns from the Privacy page; otherwise
   * it leaves the app with the MUD running.
   */
  private void handleBack() {
    String url = webView.getUrl();
    String path = url == null ? null : Uri.parse(url).getPath();
    if (path != null && !path.equals("/") && !path.equals("/index.html")) {
      if (webView.canGoBack()) webView.goBack();
      else webView.loadUrl(START_URL);
      return;
    }
    webView.evaluateJavascript(
        "(window.__tintitoNative&&window.__tintitoNative.back&&window.__tintitoNative.back())?'1':'0'",
        value -> {
          if (!"\"1\"".equals(value)) moveTaskToBack(true);
        });
  }

  /** Ask once for notifications, so the "connected" notice is visible. */
  void askForNotificationsOnce() {
    if (Build.VERSION.SDK_INT < 33) return;
    if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) {
      return;
    }
    SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
    if (prefs.getBoolean(ASKED_NOTIFICATIONS, false)) return;
    prefs.edit().putBoolean(ASKED_NOTIFICATIONS, true).apply();
    requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 1);
  }

  @Override
  public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
    super.onRequestPermissionsResult(requestCode, permissions, grantResults);
    // The connection that triggered the question is already open, and Android
    // dropped its notification. Post it again now that it may be shown.
    if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
      bridge.updateService();
    }
  }

  @Override
  protected void onDestroy() {
    if (bridge != null) bridge.closeAll();
    if (webView != null) {
      webView.removeJavascriptInterface("TinTitoNative");
      webView.destroy();
    }
    super.onDestroy();
  }

  /** Serves public/ from the APK assets; sends other links to the browser. */
  private final class AssetClient extends WebViewClient {
    @Override
    public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
      Uri uri = request.getUrl();
      if (ORIGIN_HOST.equals(uri.getHost()) && "https".equals(uri.getScheme())) return false;
      String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
      if (scheme.equals("http") || scheme.equals("https") || scheme.equals("mailto")) {
        try {
          startActivity(new Intent(Intent.ACTION_VIEW, uri));
        } catch (ActivityNotFoundException ignored) {
          // nothing can open it
        }
      }
      return true;
    }

    @Override
    public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
      Uri uri = request.getUrl();
      if (!ORIGIN_HOST.equals(uri.getHost())) {
        // The UI never loads anything from the internet.
        return error(403, "Forbidden");
      }
      String path = uri.getPath() == null ? "/" : uri.getPath();
      if (path.equals("/") || path.isEmpty()) path = "/index.html";
      if (path.contains("..") || path.contains("\\")) return error(404, "Not found");
      String asset = path.substring(1); // public/ is the APK asset root
      String ext = path.substring(path.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT);
      String mime = MIME.containsKey(ext) ? MIME.get(ext) : "application/octet-stream";
      try {
        InputStream in = getAssets().open(asset);
        Map<String, String> headers = new HashMap<>();
        headers.put("X-Content-Type-Options", "nosniff");
        headers.put("Cache-Control", "no-cache");
        if (ext.equals("html")) headers.put("Content-Security-Policy", CSP);
        String encoding = mime.startsWith("text/") || mime.endsWith("json") ? "utf-8" : null;
        return new WebResourceResponse(mime, encoding, 200, "OK", headers, in);
      } catch (IOException e) {
        return error(404, "Not found");
      }
    }

    private WebResourceResponse error(int code, String reason) {
      return new WebResourceResponse("text/plain", "utf-8", code, reason, new HashMap<>(),
          new ByteArrayInputStream(reason.getBytes(StandardCharsets.UTF_8)));
    }
  }
}
