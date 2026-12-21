# OmniPBX Webphone Developer Guide

This guide explains the two browser-phone experiences in OmniPBX: the in-page Webphone widget and the downloadable Chrome/Edge extension. It maps features to code and explains what another developer needs to reproduce them. It describes repository behavior; it is not a claim that a live PBX has been tested.

## What it is

The in-page Webphone is a SIP user agent running inside OmniPBX pages. The downloadable extension is a separate, fuller client with a persistent standalone window, page click-to-dial, Chrome context menu, browser notifications, auto-answer, and keep-registered behavior. Both connect to Asterisk over secure WebSocket (WSS); WebRTC carries media and STUN/TURN helps establish it across NAT and firewalls. Do not assume a feature present in the extension is also present in the in-page widget.

## Feature inventory

| Feature | Current implementation |
| --- | --- |
| SIP account registration | Connects to configured WSS URL, registers `sip:<extension>@<sip_domain>`, retries registration/reconnection, and exposes connection status. |
| Outbound audio call | Number input and DTMF keypad build a SIP target and start an audio call. |
| Inbound audio call | SIP delegate reports an incoming call; the main call button becomes Answer. |
| In-call controls | Hang up, microphone mute, remote audio mute, and hold/unhold. |
| DND | Stored per extension in the database; toggling DND unregisters/registers the UA and updates the API. |
| Extension selection | Owner/admin can choose from enabled Webphone extensions; ordinary users resolve to their own extension. |
| Detached window | Opens `/webphone/detached` so a call can remain in a separate page while navigating OmniPBX. |
| Status and call log | UI shows registration/call state and a small in-session event log. |
| Number helpers | Enter a number or name, keypad digits, `*`, `#`, `+`, backspace, clear; `tel:` links and `[data-phone-number]` elements can feed the dialer. |
| Admin bootstrap settings | Configure WebSocket URL, SIP domain, public host, STUN/TURN, TURN credentials, display prefix, and note; preview per-extension bootstrap JSON. |
| Browser extension provisioning | Downloads the extension demo bundle or sends bootstrap config to an installed extension via `postMessage`. |
| Desktop phone provisioning | Supplies current extension's SIP credentials/config through a separate API for desktop clients. |
| Click-to-dial from page numbers | Available in the browser extension, not the in-page widget. It scans normal page text and links, underlines recognized numbers, then copies/normalizes a clicked number and loads it into the extension phone. It has mutation-observer rescans for dynamic pages and special Google Sheets fallbacks. |
| Right-click selected number | Browser extension context-menu action “Copy and dial selected number.” |
| Auto-provision browser extension | Topbar action fetches current-user bootstrap and sends it to the installed extension; extension saves WSS/SIP/ICE/screen-pop data and starts registration. Enabled by the extension's Webphone transport; requires extension installation and an eligible account. |
| Persistent registration | Browser extension can keep registration alive in a minimized phone window after closing the visible window; it can retry connection/registration and restore a phone window for incoming calls. The in-page widget does not survive navigation. |
| Incoming call alerts | Browser extension raises an OS/browser notification and focuses/restores the softphone window. In-page widget updates its UI only. |
| Auto-answer | Implemented in the browser extension and persisted as a preference; the extension answers a newly received call when enabled. The in-page widget toggle is visual only and reports that auto-answer is not enabled. |
| Video | Not available in the in-page widget: video button is hidden, media is audio-only, and calling reports “Audio calls only.” The extension UI has a video control; check its current SIP/media implementation before claiming video works in a deployment. |
| Transfer | Not available in the in-page widget; its `R` control reports transfer unavailable. The extension has a transfer control/implementation in `softphone.js`; PBX support and live behavior still need deployment verification. |
| Volume slider | Present in in-page markup/JS but inside hidden controls, so it is not a normal visible feature in the current UI. The extension has its own visible audio controls. |

## Code map

Paths below are relative to the repository root.

| Responsibility | File |
| --- | --- |
| Shared dialer markup and control IDs | `apps/app/app/templates/components/_webphone.html` |
| Detached page and bootstrap JSON | `apps/app/app/templates/softphone/detached.html` |
| Softphone admin/settings and bootstrap preview page | `apps/app/app/templates/softphone/index.html` |
| Webphone call state, SIP user agent, events, media, UI actions | `apps/app/app/static/js/webphone.js` |
| Widget and detached layout styling | `apps/app/app/static/css/webphone.css` |
| UI routes, settings form, DND form, extension ZIP, detached window | `apps/app/app/features/softphone/ui.py` |
| JSON API and current-user/extension bootstrap routes | `apps/app/app/features/softphone/api.py` |
| Database/service logic: settings, DND, ICE, bootstrap, desktop config | `apps/app/app/services/softphone.py` |
| Request validation models | `apps/app/app/models/softphone.py` |
| Tables and initial settings | `apps/app/app/core/db.py` (search for `softphone_settings`) |
| SIP/WebSocket and media server config | `apps/app/app/services/asterisk.py` and `apps/app/app/services/turn.py` |
| SIP client libraries | `apps/app/app/static/vendor/sip-simple-user.min.js`, `apps/app/app/static/vendor/jssip.min.js` |
| Downloadable extension reference implementation | `third_party/web-softphone-demo/` |
| Extension click-to-dial DOM scanning and provisioning bridge | `third_party/web-softphone-demo/contentScript.js` |
| Extension window lifecycle, Chrome context menu, notifications, provisioning storage | `third_party/web-softphone-demo/background.js` |
| Extension phone UI, SIP call/session logic, auto-answer, ICE, screen-pop | `third_party/web-softphone-demo/softphone.js` |
| Extension permissions, content-script registration, extension entry points | `third_party/web-softphone-demo/manifest.json`, `popup.html`, `floating.html` |
| Extension behavior/version notes | `third_party/web-softphone-demo/README.md` |
| Existing ICE configuration tests | `tests/test_softphone.py` |

The topbar provisioning menu and its extension messaging are in `apps/app/app/templates/components/_topbar.html` and `apps/app/app/static/app.js`. The live overview page uses the `omnipbx:webphone-config` browser event in `apps/app/app/static/js/live_overview.js` to coordinate CRM screen-pop behavior.

### Browser extension features in more detail

These describe `third_party/web-softphone-demo/`, which is downloaded by `/softphone/extension/download` and installed separately in Chrome/Edge.

- **Click-to-dial:** `contentScript.js` detects Bangladesh local prefixes (`01`, `02`, `09`, `880`) and international `+`/`00` numbers in page text and links. It normalizes numbers (including `+8801…` to local `01…`), adds a clickable style, copies the number, opens or focuses the extension's single phone window, and fills its dial field. It skips form controls and code/preformatted areas to reduce false matches, avoids common date/time patterns, and suppresses duplicate dials briefly. A click loads the number; the user still initiates the call.
- **Dynamic pages and hard-to-read grids:** a `MutationObserver` rescans added page content. Selection/copy handlers and targeted Google Sheets fallbacks try selected text, accessible cell labels, formula-bar text, and copied text where the grid does not expose ordinary DOM text.
- **Right-click dial:** `background.js` adds a selection context-menu command, then opens/reuses the phone window with the selected number.
- **Auto-provision:** the OmniPBX topbar fetches `/api/softphone/bootstrap/current`; `app.js` posts a same-origin `OMNIPBX_PROVISION_WEB_EXTENSION` message. The extension content script validates the message origin, forwards config to its background worker, and reports a request-ID-correlated result. The worker stores credentials/settings in `chrome.storage.local`, sets auto-register/keep-registered, and opens the phone. Here “auto-provision” means install-time/account-config provisioning initiated by the user from the topbar; it does not mean the server silently installs the extension. Eligibility currently follows Webphone transport (`auto_provision_enabled_for_transport()`), not the stored extension boolean. The endpoint must remain authenticated because its config contains a SIP secret.
- **One reusable phone window:** clicking the extension icon opens/focuses a single standalone phone window. Window sizing is remembered. Calls and registration remain available while the user switches tabs or navigates ordinary pages.
- **Keep-registered and recovery:** when enabled with credentials configured, closing the visible phone can create a minimized keepalive window. The worker can restore registration at startup and after a softphone tab closes. Registration retries on network/server drops.
- **Call alerts and ringtone:** inbound calls ring in the extension UI, trigger a browser notification, and restore/focus the phone window. Notification click also opens the phone.
- **Call controls/preferences:** the extension has registration/DND, audio calls, in-call DTMF, hold, transfer, video control, auto-answer, logs, contacts, volume/speaker/microphone controls, and call duration/state. This is a broader surface than the in-page widget. The readme is the versioned behavior history; verify PBX and browser support for controls such as video/transfer before deployment.
- **Screen-pop events:** bootstrap carries a screen-pop event URL and API key. Extension `softphone.js` opens an `EventSource` to receive events; matching customer information is shown in the extension UI. The server-side API-push feature authenticates the stream and publishes events. Check `apps/app/app/features/api_push/api.py`, `apps/app/app/features/api_push/`, and `apps/app/app/services/api_push.py` for producer/auth contract.

## Request and call flow

```mermaid
sequenceDiagram
  participant Browser
  participant UI as FastAPI UI/API
  participant DB as PostgreSQL
  participant PBX as Asterisk (WSS/SIP)
  participant TURN as STUN/TURN
  Browser->>UI: GET /api/softphone/bootstrap/current
  UI->>DB: Resolve user extension, SIP settings, DND
  DB-->>UI: Extension credentials and server settings
  UI-->>Browser: Bootstrap config (WSS, SIP domain, ICE)
  Browser->>PBX: WSS connect + SIP REGISTER
  PBX-->>Browser: Registration and call events
  Browser->>PBX: SIP INVITE / answer / hang up
  Browser->>TURN: ICE checks or TURN relay as needed
```

1. The UI page renders the shared component. The detached page embeds the resolved bootstrap response in an `application/json` script element.
2. `webphone.js` loads that embedded response or calls `/api/softphone/bootstrap/current`. Owners/admins can request an extension; regular users are resolved to their own account.
3. The service only lists enabled extensions with the Webphone transport, then combines extension credentials with the configured WSS/SIP domain and ICE servers.
4. The browser creates `OmniSipSimpleUser`, connects/registers, and updates status through SIP delegate events.
5. Calls use audio constraints. Peer-connection events attach remote audio streams and update call state.
6. DND posts to `/api/softphone/dnd/{extension}` and saves the state. DND currently also controls registration state in the browser client.

## Routes and payloads

### UI routes

- `GET /softphone`: admin/settings view, extension bootstrap preview, DND state.
- `POST /softphone/settings`: save global softphone settings.
- `POST /softphone/dnd/{extension}`: form-based DND update.
- `GET /softphone/extension/download`: ZIP of `third_party/web-softphone-demo`.
- `GET /webphone/detached`: detached Webphone page.

### JSON routes

- `GET /api/softphone/settings`: read settings.
- `POST /api/softphone/settings`: validate/save settings.
- `GET /api/softphone/bootstrap?extension=...`: build a bootstrap for an explicit extension; protect this route according to the app's permission middleware.
- `GET /api/softphone/bootstrap/current`: resolve current user or permitted admin-selected extension.
- `GET /api/softphone/desktop/current`: current desktop SIP provisioning details.
- `POST /api/softphone/dnd/{extension}` with `{"enabled": true|false}`: persist per-extension DND. Regular users may only modify their own extension.

The browser bootstrap includes extension/display name, SIP secret, transport/context, WSS URL, SIP domain, ICE servers, readiness flags, DND state, and screen-pop event configuration. **The SIP secret is intentionally needed by the browser SIP client.** Keep this endpoint authenticated and permission-checked, avoid caching its response, and do not write credential-bearing payloads to logs.

## Recreate the feature in another application

1. **Define the call-account contract.** Store an extension, SIP auth username/secret, SIP domain, WebSocket URL, enabled state, and a transport that identifies WebRTC clients. Define which signed-in user may use each extension.
2. **Build a protected bootstrap endpoint.** Resolve the signed-in account server-side, validate any admin-selected extension, and return only the credentials/settings needed by that client. Mark responses `Cache-Control: no-store`.
3. **Provision the PBX/network.** Configure Asterisk WebSocket transport and SIP endpoints, TLS/WSS proxying, RTP, and optional STUN/TURN. Use HTTPS for the app and WSS for signaling. Ensure browser certificates are trusted and firewall/NAT rules support signaling and media.
4. **Create a small phone UI.** Include registration status, extension identity, number field, DTMF keypad, call/answer/hangup, mute, hold, DND, and error/status feedback. Make control state reflect the actual SIP session.
5. **Connect a maintained SIP/WebRTC client.** Supply WSS, SIP AOR, auth data, audio elements, and ICE server config. Handle connect, register, incoming call, established, hold, disconnect, and failure events. Avoid exposing credentials outside the authenticated session.
6. **Persist server-side preferences.** DND and softphone configuration belong in authenticated APIs and storage, with role/ownership checks. Do not rely on hiding controls in HTML as authorization.
7. **Support a separate window if needed.** Render the same component with the same authenticated bootstrap, and warn that an in-page call may end on navigation if there is no detached client.
8. **Implement feature claims honestly.** Do not display video or transfer as working until the client, PBX dialplan/permissions, signaling, media, and integration tests support them. Auto-answer requires call policy and actual incoming-call handling, not only a toggle.
9. **Verify end to end.** Validate authenticated bootstrap behavior, unauthorized extension rejection, DND persistence, registration, inbound/outbound calls, two-way audio, disconnect recovery, and TURN relay from a network where direct ICE fails. Unit tests of config generation do not replace calls between real clients.

10. **If building the extension integrations,** add only the required manifest permissions, keep the service worker responsible for durable window/storage/notification tasks, and keep page DOM scanning inside a content script. Validate `window.postMessage` origin and correlate requests/results with IDs. Treat page text as untrusted input, normalize before dial, and document which host pages the extension can access.

## Current implementation notes for developers

- `resolve_current_webphone()` enforces the intended extension selection rules; keep those rules at the service/API layer when changing the UI.
- `build_softphone_bootstrap()` marks `webrtc_ready` based on extension transport and resolved WSS/SIP domain. The phone's enabled/readiness fields have distinct meanings; do not treat a globally enabled checkbox as proof of PBX readiness.
- `_resolved_webphone_settings()` derives defaults from request/app settings. Review proxy headers and trusted-host handling when deploying behind a reverse proxy.
- The JS number normalizer and SIP target helper are the right places to adjust dial-string policy. Coordinate that policy with the PBX dialplan.
- Incoming/outgoing sessions and media are held in the `state` object near the start of `webphone.js`; UI state updates should follow actual SIP delegate events.
- Current in-page widget limitations are explicit in code: audio-only media, no transfer, and auto-answer is a visual toggle only. The extension is a separate product surface with more behavior; use its README and source rather than extrapolating from the widget.

## Related project docs

- `README.md` → “Softphone, Webphone, Desktop Provisioning” for the concise route map.
- `docs/complete-build-and-architecture-guide.md` for deployment, TLS, WSS, firewall, and system architecture context.
- `docs/legacy-feature-inventory.md` for historical feature inventory context.
