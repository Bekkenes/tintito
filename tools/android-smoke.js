#!/usr/bin/env bun
/* Drives the debug APK on a running emulator or device over adb.
 *   (cd android && ./gradlew assembleDebug)
 *   bun tools/android-smoke.js android/app/build/outputs/apk/debug/app-debug.apk
 * Reinstalls the debug app, so its settings are lost. Checks what unit tests
 * cannot: the foreground service, the notification, and the back gesture.
 */
const APK = process.argv[2];
const PKG = 'io.github.bekkenes.tintito.debug';
const ACTIVITY = `${PKG}/io.github.bekkenes.tintito.MainActivity`;
const PHONE_LOOPBACK = '10.0.2.2'; // this machine, as the emulator sees it
const IAC = 255, WILL = 251, WONT = 252, ECHO = 1;

const failures = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function adb(...args) {
  const p = Bun.spawnSync(['adb', ...args]);
  return p.stdout.toString().trim();
}
const pid = () => adb('shell', 'pidof', PKG);

function check(ok, name) {
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}`);
  if (!ok) failures.push(name);
}

async function until(fn, ms = 8000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try { if (await fn()) return true; } catch {}
    await sleep(250);
  }
  return false;
}

/** Run an expression in the app's WebView through its devtools socket. */
async function js(expression) {
  adb('forward', 'tcp:9333', `localabstract:webview_devtools_remote_${pid()}`);
  const pages = await (await fetch('http://127.0.0.1:9333/json')).json();
  const ws = new WebSocket(pages.find((p) => p.type === 'page').webSocketDebuggerUrl);
  try {
    return await new Promise((resolve, reject) => {
      setTimeout(() => reject(new Error('devtools timed out')), 5000);
      ws.onerror = () => reject(new Error('devtools failed'));
      ws.onopen = () => ws.send(JSON.stringify({
        id: 1, method: 'Runtime.evaluate', params: { expression, returnByValue: true },
      }));
      ws.onmessage = (e) => resolve(JSON.parse(e.data).result?.result?.value);
    });
  } finally {
    ws.close();
  }
}

async function launch() {
  adb('shell', 'am', 'start', '-W', '-n', ACTIVITY);
  return until(() => js('!!window.__tintito'), 30000);
}

const connect = (host, port) => js(`(() => {
  document.querySelector('#hostInput').value = '${host}';
  document.querySelector('#portInput').value = '${port}';
  document.querySelector('#connectForm').requestSubmit();
})()`);
const send = (text) => js(`(() => {
  document.querySelector('#cmd').value = ${JSON.stringify(text)};
  document.querySelector('#composer').requestSubmit();
})()`);
const status = () => js(`document.querySelector('#statusPill').dataset.state`);
const leave = () => js(`document.querySelector('#btnLeave').click()`);
const notified = () => adb('shell', 'dumpsys', 'notification', '--noredact')
  .split('NotificationRecord(').slice(1).some((r) => r.startsWith('0x') && r.split('\n')[0].includes(`pkg=${PKG} `));

function tapAllow() {
  adb('shell', 'uiautomator', 'dump', '/sdcard/ui.xml');
  const m = adb('shell', 'cat', '/sdcard/ui.xml')
    .match(/permission_allow_button"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"/);
  if (!m) return false;
  const [x1, y1, x2, y2] = m.slice(1).map(Number);
  adb('shell', 'input', 'tap', String((x1 + x2) >> 1), String((y1 + y2) >> 1));
  return true;
}

// A MUD that asks for a password when told to, and remembers every byte.
const got = [];
const mud = Bun.listen({
  hostname: '0.0.0.0',
  port: 0,
  socket: {
    open(s) { s.write('Welcome to the smoke test\r\n> '); },
    data(s, chunk) {
      got.push(...chunk);
      const line = chunk.toString();
      if (line.startsWith('login')) s.write(Uint8Array.from([IAC, WILL, ECHO, ...Buffer.from('Password: ')]));
      if (line.startsWith('hunter2')) s.write(Uint8Array.from([IAC, WONT, ECHO, ...Buffer.from('\r\nHi!\r\n> ')]));
    },
  },
});

adb('uninstall', PKG);
if (!adb('install', '-r', APK).includes('Success')) throw new Error('could not install the APK');
check(await launch(), 'the app starts');

// A freshly booted emulator can be slow to draw the first terminal.
const started = Date.now();
await connect(PHONE_LOOPBACK, mud.port);
const connected = await until(async () => await status() === 'connected', 30000);
check(connected, `connects to a MUD (${Date.now() - started} ms)`);
check(await until(tapAllow, 15000), 'asks for the notification permission');
// Android may hold a service's notification back for ten seconds.
const shown = await until(notified, 20000);
check(shown, 'the notification appears once it is allowed');
if (!shown) {
  console.log(adb('shell', `dumpsys package ${PKG} | grep POST_NOTIFICATIONS`));
  console.log(adb('shell', `dumpsys notification --noredact | grep -m 20 ${PKG}`));
  console.log(adb('shell', `dumpsys activity services ${PKG}`));
}

await send('login');
check(await until(() => js(`document.querySelector('#cmd').type === 'password'`)), 'the password is hidden while typing');
await send('hunter2');
check(await until(() => js(`document.querySelector('#cmd').type === 'text'`)), 'ordinary input comes back afterwards');
check(!(await js('JSON.stringify(window.__tintito.state.history)')).includes('hunter2'), 'the password is not in the history');
await leave();
check(await until(() => !notified()), 'the notification goes away on disconnect');

for (const [name, host, port] of [
  ['a mistyped host name', 'no-such-mud.invalid', 4000],
  ['a refused port', '127.0.0.1', 1],
]) {
  let crashes = 0;
  for (let i = 0; i < 5; i++) {
    const before = pid();
    await connect(host, port).catch(() => {});
    await sleep(2500);
    if (pid() !== before) {
      crashes++;
      await launch();
    }
    await leave().catch(() => {});
  }
  check(crashes === 0, `${name} does not crash the app (${crashes} of 5 crashed)`);
}
// Android gives a service a few seconds before it complains.
const before = pid();
await sleep(12000);
check(pid() === before, 'the app is still running a while later');
check(!notified(), 'failed connections leave no notification');

await js(`document.querySelector('a[href="/privacy.html"]').click()`);
check(await until(() => js(`location.pathname === '/privacy.html'`)), 'the Privacy page opens');
adb('shell', 'input', 'keyevent', 'KEYCODE_BACK');
check(await until(() => js(`!!document.querySelector('#welcome')`)), 'Back on the Privacy page returns to the start screen');
check(adb('shell', 'dumpsys', 'activity', 'activities').split('\n')
  .some((l) => /ResumedActivity/.test(l) && l.includes(PKG)), 'the app is still in front');

mud.stop(true);
if (failures.length) {
  console.log(adb('logcat', '-d', '-s', 'AndroidRuntime:E').slice(-3000));
  console.log(`${failures.length} failed`);
}
process.exit(failures.length ? 1 : 0);
