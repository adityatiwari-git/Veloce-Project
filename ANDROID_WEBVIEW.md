# Veloce — Android WebView Shell Guide (API 36)

Checklist and integration notes for wrapping Veloce as an Android 16 (API 36) `.aab` shell app using Kotlin + `WebView`.

## 1. Core WebView Configuration

- **Target SDK:** Android 16 (API 36).
- **Start URL:** `https://<BASE_DOMAIN>/` (e.g., `https://veloce.in/`).
- Enable JavaScript and DOM storage (required for Razorpay Checkout, preview editor, and tab state).
- Disable file access from URLs (`allowFileAccessFromFileURLs = false`, `allowUniversalAccessFromFileURLs = false`).
- Keep `mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW` so all pages and assets stay strictly HTTPS.
- Keep third-party cookies disabled unless explicitly required for payment verification, and ensure `CookieManager.getInstance().flush()` runs after login.

## 2. External UPI & Payment Intent Handling

Razorpay UPI Checkout triggers custom URL schemes to open native apps (Google Pay, PhonePe, Paytm, BHIM). Intercept them inside `WebViewClient.shouldOverrideUrlLoading`:

- Handle schemes: `upi://`, `intent://`, `tez://`, `phonepe://`, `paytmmp://`, `bhim://`.
- For `upi://`, `tez://`, `phonepe://`, `paytmmp://`: launch `Intent(Intent.ACTION_VIEW, uri)` inside a `try/catch (ActivityNotFoundException)` and show a calm message if no UPI app is installed.
- For `intent://`: parse via `Intent.parseUri(url, Intent.URI_INTENT_SCHEME)` and launch safely; fall back to `browser_fallback_url` only if it uses `https://`.
- Never open `javascript:` or `file://` intents externally.

## 3. Navigation, Refresh & Offline Fallback

- **Back button:** register an `OnBackPressedCallback` that calls `webView.goBack()` when `webView.canGoBack()` is true.
- **Pull-to-refresh:** wrap `WebView` in `SwipeRefreshLayout` and call `webView.reload()` on swipe (stop refreshing inside `onPageFinished`).
- **Offline fallback:** in `onReceivedError` (main frame only), load `https://<BASE_DOMAIN>/offline/` or a bundled local asset matching `templates/builder/offline.html`.

## 4. Edge-to-Edge & Safe-Area Insets

Android 15+ enforces edge-to-edge layout on API 35/36. Veloce templates already include:
- `<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">`
- CSS `env(safe-area-inset-top)` / `env(safe-area-inset-bottom)` / left / right padding.

Apply `WindowInsetsCompat.Type.systemBars()` padding on the root Android container if your WebView overlays status or gesture bars.

## 5. App Links (`assetlinks.json`)

When ready to verify Android App Links, host:

`https://<BASE_DOMAIN>/.well-known/assetlinks.json`

with your package name and Play App Signing SHA-256 certificate fingerprint.

## 6. Google Play Payments & India Compliance Notes

- Review **Google Play Payments policy** and **India User Choice Billing (UCB)** / alternative billing requirements before submitting a paid `.aab`.
- Web-only digital service subscriptions/hosting purchased outside the app may follow different rules than in-app UPI triggers. Confirm the exact billing flow allowed for your app category in Play Console prior to release.
- Keep `templates/builder/privacy.html` and `templates/builder/terms.html` live and linked inside your Play Store listing (Data Safety form: note in-memory PDF processing, no raw IP analytics storage, and 60-day post-expiry retention).
