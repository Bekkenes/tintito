/* TinTito transports.
 *
 * The UI talks to a MUD through an object shaped like a WebSocket:
 * readyState, send(json), close(), and open/message/error/close events.
 * Messages are the same in every transport. From the connection side: JSON
 * strings ({type: "status"} and {type: "echo", server: bool}, which says
 * whether the MUD echoes input itself), and ArrayBuffer chunks of terminal
 * bytes. From the UI: JSON {type: "input"} with the line as text in `data`,
 * or as base64 bytes in `b64` when the MUD does not use UTF-8, plus "raw",
 * "resize" and "ping".
 *
 * - In a browser, that object is a real WebSocket to the Bun bridge.
 * - In a native shell (the Android and Linux apps), the host injects a
 *   `TinTitoNative` object and the shell opens telnet/TLS itself, so no
 *   bridge is needed.
 */

const CONNECTING = 0;
const OPEN = 1;
const CLOSING = 2;
const CLOSED = 3;

function nativeHost() {
  const host = globalThis.TinTitoNative;
  return host && typeof host.connect === 'function' ? host : null;
}

export const isNative = nativeHost() !== null;

/** Name of the native shell ("android", "linux"), or "" in a browser. */
export function nativePlatform() {
  const host = nativeHost();
  if (!host) return '';
  try { return String(host.platform?.() || 'native'); } catch { return 'native'; }
}

/**
 * Desktop extras from a desktop shell (the Linux app), or null:
 * { theme: {name, mode, vars} | null, autostart: {enabled, hidden} | null,
 *   tray: boolean, setAutostart(enabled, hidden) }.
 * The shell fires a `tintito-desktop` event on window when any of it changes.
 */
export function nativeDesktop() {
  const desktop = nativeHost()?.desktop;
  return desktop && typeof desktop === 'object' ? desktop : null;
}

function base64ToBuffer(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out.buffer;
}

const sockets = new Map();
let nextId = 1;

// The native shell calls this with events for a socket id.
// kind: "open" | "text" | "data" (base64) | "error" | "close"
globalThis.__tintitoNative = Object.assign(globalThis.__tintitoNative || {}, {
  emit(id, kind, payload, code, reason) {
    const sock = sockets.get(id);
    if (sock) sock._emit(kind, payload, code, reason);
  },
  // The system back gesture: close an open dialog, or report false so the
  // shell can send the app to the background without dropping the MUD.
  back() {
    const dialog = document.querySelector('dialog[open]');
    if (dialog) {
      dialog.close();
      return true;
    }
    return false;
  },
});

class NativeSocket extends EventTarget {
  constructor(params) {
    super();
    this.id = nextId++;
    this.readyState = CONNECTING;
    this.binaryType = 'arraybuffer';
    sockets.set(this.id, this);
    const host = nativeHost();
    // Defer so callers can attach listeners first, like a WebSocket.
    queueMicrotask(() => {
      try {
        host.connect(
          this.id,
          String(params.host),
          Number(params.port) | 0,
          !!params.tls,
          Number(params.cols) | 0,
          Number(params.rows) | 0,
          String(params.charset || 'utf-8'),
        );
      } catch {
        this._emit('error');
        this._emit('close', null, 1006, '');
      }
    });
  }

  _emit(kind, payload, code, reason) {
    if (this.readyState === CLOSED) return;
    if (kind === 'open') {
      this.readyState = OPEN;
      this.dispatchEvent(new Event('open'));
    } else if (kind === 'text') {
      this.dispatchEvent(new MessageEvent('message', { data: String(payload) }));
    } else if (kind === 'data') {
      this.dispatchEvent(new MessageEvent('message', { data: base64ToBuffer(payload) }));
    } else if (kind === 'error') {
      this.dispatchEvent(new Event('error'));
    } else if (kind === 'close') {
      this.readyState = CLOSED;
      sockets.delete(this.id);
      this.dispatchEvent(new CloseEvent('close', { code: code || 1000, reason: reason || '' }));
    }
  }

  send(text) {
    if (this.readyState !== OPEN) throw new Error('Socket is not open.');
    nativeHost().send(this.id, String(text));
  }

  close() {
    if (this.readyState === CLOSED || this.readyState === CLOSING) return;
    this.readyState = CLOSING;
    try { nativeHost().close(this.id); } catch {}
    // A WebSocket reports its close later, never inside close().
    queueMicrotask(() => this._emit('close', null, 1000, ''));
  }
}

/**
 * Open a connection to a MUD.
 * params: { host, port, tls, cols, rows, charset }
 */
export function openTransport(params) {
  if (isNative) return new NativeSocket(params);
  const url = new URL('/ws', location.href);
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  url.searchParams.set('host', params.host);
  url.searchParams.set('port', String(params.port));
  url.searchParams.set('tls', params.tls ? '1' : '0');
  url.searchParams.set('cols', String(params.cols));
  url.searchParams.set('rows', String(params.rows));
  url.searchParams.set('charset', params.charset);
  const ws = new WebSocket(url);
  ws.binaryType = 'arraybuffer';
  return ws;
}

export const TransportState = { CONNECTING, OPEN, CLOSING, CLOSED };
