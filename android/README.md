# TinTito for Android

A native Android app that shows the same UI as the PWA (`public/`) in a WebView and connects to MUDs **directly** over telnet or TLS from the phone. No Bun bridge, no server, no account.

```text
public/ UI  ──TinTitoNative (JS interface)──▶  TelnetSession (Java)  ──TCP/TLS──▶  MUD
```

- `public/transport.js` picks the transport: a WebSocket to the Bun bridge in a browser, or the `TinTitoNative` object the app injects. The UI code is the same in both.
- `TelnetFilter.java` is a port of `server/telnet.js` (NAWS, TTYPE, CHARSET, ECHO, SGA; everything else declined). `TelnetSession.java` owns the socket and sends the same status messages as the bridge.
- `MainActivity.java` serves `public/` from the APK assets at a private `https://appassets.androidplatform.net/` origin, so ES modules, fonts and `localStorage` work as on the web. The page cannot load anything from the internet, and links open in the browser.
- `ConnectionService.java` is a foreground service with a quiet notification while a MUD is connected, so Android does not freeze the app and drop the connection when you switch apps. Swiping TinTito away from recents disconnects.
- TLS checks the certificate and host name; self-signed certificates are rejected, like the bridge.
- Plain Java and the Android SDK only. No AndroidX, Google Play Services, Kotlin, trackers or other dependencies (JUnit is test-only).

## Build

Needs JDK 17+ and the Android SDK (platform 36). From `android/`:

```bash
./gradlew testDebugUnitTest   # telnet filter + socket round trip (JVM)
./gradlew assembleDebug       # app/build/outputs/apk/debug/app-debug.apk
./gradlew assembleRelease     # unsigned unless a keystore is configured
```

The debug build installs next to a release build (`io.github.bekkenes.tintito.debug`).

GitHub Actions (`.github/workflows/android.yml`) runs the tests and lint and builds both APKs on every push and pull request. Download them from the run's **tintito-apk** artifact, or on a phone from the **Android preview** pre-release, which CI refreshes with the latest debug APK from `main` and from pull requests in this repo. The **emulator** job then drives the debug APK on an Android 14 emulator with `tools/android-smoke.js` (failed connections, notification, password prompt, back gesture). Pushing a tag like `v0.2.0` also attaches the APKs to a GitHub release.

## Signing your own release APK

F-Droid signs the builds it publishes with its own key, so you only need a key of your own to share APKs outside F-Droid (GitHub releases, sending it to friends).

1. Create a key once and keep it safe; losing it means users must uninstall to update. Back up the file and its password outside the repo:

   ```bash
   keytool -genkeypair -v -keystore tintito-release.jks -alias tintito \
     -keyalg RSA -keysize 4096 -validity 10000
   ```

2. Add these repository secrets under **Settings → Secrets and variables → Actions**:
   - `TINTITO_KEYSTORE_BASE64`: output of `base64 -w0 tintito-release.jks`
   - `TINTITO_KEYSTORE_PASSWORD`, `TINTITO_KEY_ALIAS` (`tintito`), `TINTITO_KEY_PASSWORD` (the same as the keystore password for keys made as above)

CI then signs the release APK on `main`, on tags and on manual runs, checks the signature, and attaches it to `v*` releases as `tintito-<version>.apk`. Pull request builds stay unsigned. Locally, set the same names as environment variables, with `TINTITO_KEYSTORE` pointing at the `.jks` file.

## Releasing a new version

1. Bump `versionCode` (+1) and `versionName` in `app/build.gradle`.
2. Add `fastlane/metadata/android/en-US/changelogs/<versionCode>.txt`.
3. Commit, tag `v<versionName>`, and push the tag. F-Droid picks up new tags by itself once the app is listed.

## Publishing on F-Droid

F-Droid builds the app from this repository's source and signs it. The repo is already set up for that: MIT licence, no proprietary dependencies, `dependenciesInfo` disabled, and store texts, icon, and screenshots under `fastlane/metadata/android/` at the repo root.

1. Merge the Android work and push a `v0.2.1` tag (`v0.1.0` is the earlier web release).
2. Fork [fdroiddata](https://gitlab.com/fdroid/fdroiddata) on GitLab (needs a GitLab account).
3. Copy `android/fdroid/io.github.bekkenes.tintito.yml` to `metadata/io.github.bekkenes.tintito.yml` in the fork and put the tag's commit hash in `commit:`.
4. Optionally check it locally with `fdroid lint io.github.bekkenes.tintito` and `fdroid build -v -l io.github.bekkenes.tintito` (from `fdroidserver`).
5. Open a merge request using the **App inclusion** template. Reviewers usually reply within days to a few weeks.

**Anti-features:** none should apply. There is no tracking, no ads, and no non-free network service; the MUDs are servers the user picks.

Later, if you want F-Droid to ship APKs signed with *your* key, F-Droid supports reproducible builds: add your certificate's SHA-256 as `AllowedAPKSigningKeys` and a `binary:` URL to your GitHub release APK in the metadata, and F-Droid publishes your APK when its own build matches byte for byte.
