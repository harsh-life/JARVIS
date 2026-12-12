# Android client releases

How a release build of the Android client is made, what the build refuses, and what
evidence a release keeps. The gate and the verification live in
`android/app/build.gradle.kts` (`ReleaseAppLinkHost`, `checkReleaseConfiguration`,
`checkReleaseSigning`, `verifyRelease`). CI checks the gate on every push (`ci.yml`,
job `android`, step "Release gate").

**The Real-Data Gate is unchanged:** a signed, verified APK is still a disposable/test-data
build until `docs/RELEASE_VALIDATION.md` says otherwise.

## 1. What makes an APK release-ready

| Build | What it is | Release-ready? |
|---|---|---|
| `assembleDebug` | Debug build. Any App Link host, or none (the `app-link-host.invalid` placeholder). | No |
| `assembleRelease`, no key | `app-release-unsigned.apk`: shrunk, production host, **unsigned**. Fit for static analysis (for example REA), not for installation or distribution. The build prints an `UNSIGNED release` warning. | **No** |
| `verifyRelease`, with the key | Signed with the operator's release key, verified, and its release record written. | **Yes**, once the record is kept (§4) |

Only an APK that passed `verifyRelease` and whose release record is kept may be called
release-ready.

## 2. The App Link host is mandatory for a release

A release cannot be packaged (`packageRelease` or `packageReleaseBundle`, so also
`assembleRelease`, `bundleRelease` and `installRelease`) unless
`-Pjarvis.appLinkHost=<host>` is supplied and passes the rules. A build with the placeholder
would look valid but its browser sign-in could never return to the app.

The gate fails in seconds, before anything is compiled. Compiling or unit-testing the release
variant, and every debug task, are unaffected.

The host must be the server's stable public hostname, the same host as `server.base_url` and
`android.app_links.base_url` (`docs/DEPLOYMENT.md` §2). The rules refuse:

- a missing or blank value;
- anything that is not a bare, lowercase, fully qualified hostname: a scheme, port, path, user,
  wildcard, trailing dot, uppercase letter or invalid DNS label (internationalized names must be
  in punycode);
- IP addresses (`10.0.2.2`, `127.0.0.1`, `[::1]`);
- reserved and non-production names: `.invalid`, `.test`, `.localhost`, `.local`, `.example`,
  `.internal`, `.intranet`, `.lan`, `.home`, `.corp`, `.localdomain`, `.home.arpa`, `.onion`,
  and `example.com`/`.net`/`.org`;
- throwaway tunnels and wildcard DNS, whose names change or resolve to whatever they embed:
  `trycloudflare.com` (quick tunnels), the ngrok domains, `loca.lt`, `localtunnel.me`,
  `serveo.net`, `localhost.run`, `lhr.life`, `pinggy.link`, `nip.io`, `sslip.io`, `xip.io`,
  `traefik.me`, `localtest.me`, `lvh.me`.

A Cloudflare **named** tunnel on your own domain is fine; only quick-tunnel names are refused.
The rules and their accept and refuse tables are `ReleaseAppLinkHost` in the build script;
`./gradlew :app:verifyReleaseGateRules` checks them. Debug builds keep accepting any host, so
local tunnels and emulator loopback still work for development.

## 3. Signing

No key is committed (`*.jks` and `*.keystore` are ignored). The operator's release key is
supplied at build time:

| Input | How it is passed |
|---|---|
| Keystore path | `-Pjarvis.signing.storeFile=/absolute/path/release.p12` |
| Key alias | `-Pjarvis.signing.keyAlias=<alias>` |
| Keystore password | environment `JARVIS_SIGNING_STORE_PASSWORD` |
| Key password | environment `JARVIS_SIGNING_KEY_PASSWORD` (defaults to the keystore password, as PKCS#12 requires) |

Passwords are read only from the environment, so they stay out of command lines, shell history
and `gradle.properties`. A partial configuration (for example a path without a password, or a
path that does not exist) is refused rather than silently producing an unsigned APK.

Creating the release key is an owner decision with no undo: Android only accepts an update signed
by the same key, and the key's SHA-256 is what the server publishes in Digital Asset Links.
Create it once, keep it out of the repository, and back it up (with its passwords) somewhere
that survives losing this machine.

## 4. Building and verifying a release

```bash
cd android
export JARVIS_SIGNING_STORE_PASSWORD='…'          # from your password manager
./gradlew --no-daemon :app:verifyRelease \
  -Pjarvis.appLinkHost=jarvis.your-domain.tld \
  -Pjarvis.signing.storeFile=/secure/path/jarvis-release.p12 \
  -Pjarvis.signing.keyAlias=jarvis
```

`verifyRelease` builds the signed APK and then refuses it unless:

- `apksigner verify` (build-tools) passes with exactly one signer, and the v2 or v3 scheme verifies;
- the signer is not the Android debug certificate;
- the **shipped** manifest declares the requested App Link host (read back from the APK with
  `aapt2`), and every host it declares passes the rules of §2.

It writes `android/app/build/outputs/release-record/release-record.json`: the APK name, size
and SHA-256, the commit, the App Link hosts, the signer's DN and certificate SHA-256, and the
verified schemes. The certificate SHA-256 is printed as `AA:BB:…`, exactly what
`android.app_links.sha256_cert_fingerprints` takes (`docs/DEPLOYMENT.md` §2 step 5).

### Keep the evidence together

`build/` is disposable. For each release, copy into one folder outside the repository:

1. the signed APK (`app/build/outputs/apk/release/app-release.apk`);
2. `release-record.json`;
3. the static-analysis report of **that same APK**, for example with REA:
   `rea inspect-android-package <apk> --detail summary --evidence_output <folder>/rea-package`
   and `rea inspect-apk-signature <apk> --json > <folder>/rea-signature.json`.

Check that the APK SHA-256 in the record matches the one in the REA output, so the record and
the report describe the same bytes.

## 5. Supported ABIs

The APK targets `arm64-v8a`, `armeabi-v7a` and `x86_64` for the animated character's native
library, and those three are the supported Android ABIs. 32-bit `x86` is **not supported** for
the animated character (OD-AND-ABI-1, owner decision 2026-12-12, `docs/DECISION_REGISTER.md` §2Q): other
libraries in the APK still ship `x86`, so the app installs and runs there, but
`libjarvis_rig.so` is absent and the character shows its static images (`RigNative`,
`docs/CHARACTER_RIG.md` §3). See `docs/PLATFORM_SUPPORT.md`.
