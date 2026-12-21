# OmniPBX Developer Master Integration & Code Reference
**Version:** 2.0 (OmniPBX Unified WebRTC, Live Events & REST API)  
**Target Audience:** Frontend, Backend, and Full-Stack Developers integrating CRM / ERP platforms with OmniPBX.

---

## Table of Contents
1. [Architecture & Crucial Connection Rules](#1-architecture--crucial-connection-rules)
2. [The Two WebSockets Explained](#2-the-two-websockets-explained)
3. [Voice Calling Webphone (WebRTC / SIP over WSS)](#3-voice-calling-webphone-webrtc--sip-over-wss)
   - [JsSIP Production Implementation](#jssip-production-implementation)
   - [SIP.js / SimpleUser Implementation](#sipjs--simpleuser-implementation)
   - [Audio & Media Constraints](#audio--media-constraints)
4. [Real-Time CRM Events WebSocket (`/ws/crm`)](#4-real-time-crm-events-websocket-wscrm)
   - [Connecting with API Key](#connecting-with-api-key)
   - [Event Schema & Lifecycle](#event-schema--lifecycle)
   - [Complete JavaScript Screen-Pop / Popup Handler](#complete-javascript-screen-pop--popup-handler)
5. [OmniPBX REST API (`/crm-api`)](#5-omnipbx-rest-api-crm-api)
   - [Authentication](#authentication)
   - [Click-to-Call / Originate](#click-to-call--originate)
   - [Auto-Fetch Agent WebRTC Config](#auto-fetch-agent-webrtc-config)
   - [Pull Historical Call Logs](#pull-historical-call-logs)
   - [Download / Stream Call Audio Recording](#download--stream-call-audio-recording)
   - [Manage Callbacks & Follow-ups](#manage-callbacks--follow-ups)
6. [Webhook Push Receiver (OmniPBX &rarr; CRM)](#6-webhook-push-receiver-omnipbx--crm)
   - [Call-Log Webhook Payload](#call-log-webhook-payload)
   - [Backend Controller Verification (PHP / Laravel & Node.js)](#backend-controller-verification)
7. [Agent Extension Mapping Rules](#7-agent-extension-mapping-rules)
8. [Troubleshooting & Common Integration Traps](#8-troubleshooting--common-integration-traps)

---

## 1. Architecture & Crucial Connection Rules

### Port 8444 vs Port 8089 (The Most Common Pitfall)
* **Port 8444 (Public HTTPS & WSS Proxy)**: Handled by Caddy Reverse Proxy. **ALL browser WebSockets (`wss://`) and HTTPS API calls MUST connect to port 8444** (or port `443` in production with a public domain and trusted SSL).
* **Port 8089 (Internal Asterisk Listener)**: This port is internal to the OmniPBX Docker/Linux network. **Do NOT connect browser clients directly to 8089**. Caddy securely routes `/ws*` traffic to port 8089 internally.

### Self-Signed SSL Certificate Requirement for IP Deployments
When accessing OmniPBX via local IP (such as `192.168.8.53:8444`):
> [!IMPORTANT]
> Modern web browsers (Google Chrome, Microsoft Edge, Mozilla Firefox, Safari) **silently terminate WSS connections** to IP addresses unless the self-signed certificate is accepted.
> **Action Required**: Every developer and CRM agent must open `https://192.168.8.53:8444` in their browser tab once, click **"Advanced" &rarr; "Proceed to 192.168.8.53 (unsafe)"**. Once accepted, all secure WebSockets (`wss://`) will connect immediately.

---

## 2. The Two WebSockets Explained

OmniPBX provides **two distinct WebSocket connections** for different purposes:

```mermaid
flowchart TD
    Client["CRM / Web Browser"]
    Caddy["OmniPBX Caddy Reverse Proxy (:8444)"]
    Asterisk["Asterisk PBX (:8089) - PJSIP WebRTC"]
    FastAPI["FastAPI App (:8000) - CRM Engine"]

    Client -- "wss://192.168.8.53:8444/ws (Subprotocol: sip)" --> Caddy
    Caddy -- "Proxy /ws* to Asterisk" --> Asterisk
    
    Client -- "wss://192.168.8.53:8444/ws/crm?api_key=..." --> Caddy
    Caddy -- "Proxy /ws/crm* to App" --> FastAPI
```

| WebSocket Endpoint | Handled By | Subprotocol | Purpose | Authentication |
| :--- | :--- | :--- | :--- | :--- |
| `wss://192.168.8.53:8444/ws` | Asterisk PJSIP | `sip` | Audio calling, SIP registration, WebRTC media signaling | SIP Extension & Secret |
| `wss://192.168.8.53:8444/ws/crm` | FastAPI App | None (JSON) | Live call notifications (`call.ringing`, `call.answered`, screen pop) | `?api_key=...` or `X-API-Key` |

---

## 3. Voice Calling Webphone (WebRTC / SIP over WSS)

### JsSIP Production Implementation
JsSIP is the recommended lightweight SIP user agent for browser calling.

#### HTML Setup
Include JsSIP and the audio playback element:
```html
<!-- Load JsSIP Library -->
<script src="https://cdn.jsdelivr.net/npm/jssip@3.10.1/dist/jssip.min.js"></script>

<!-- Remote Audio Output Element (Must be autoplay) -->
<audio id="omniRemoteAudio" autoplay></audio>
```

#### Complete JavaScript Controller (`webphone.js`)
```javascript
class OmniWebphone {
    constructor(config) {
        this.serverHost = config.serverHost || '192.168.8.53:8444';
        this.sipDomain = config.sipDomain || this.serverHost.split(':')[0];
        this.extension = String(config.extension).trim(); // e.g. "101"
        this.password = String(config.password);          // Extension SIP secret
        this.wsUrl = config.wsUrl || `wss://${this.serverHost}/ws`;
        this.stunServer = config.stunServer || 'stun:stun.l.google.com:19302';

        this.ua = null;
        this.currentSession = null;
        this.remoteAudio = document.getElementById('omniRemoteAudio');
    }

    init() {
        // 1. Configure WebSocket socket interface (subprotocol 'sip' is handled automatically by JsSIP)
        const socket = new JsSIP.WebSocketInterface(this.wsUrl);

        // 2. Configure SIP UserAgent
        const configuration = {
            sockets: [socket],
            uri: `sip:${this.extension}@${this.sipDomain}`,
            password: this.password,
            display_name: `Agent ${this.extension}`,
            register: true,
            session_timers: false,
            register_expires: 300,
            connection_recovery_min_interval: 2,
            connection_recovery_max_interval: 30
        };

        this.ua = new JsSIP.UA(configuration);

        // 3. UserAgent Event Handlers
        this.ua.on('connecting', () => console.log('[Webphone] Connecting to WebSocket...'));
        this.ua.on('connected', () => console.log('[Webphone] WebSocket connected.'));
        this.ua.on('disconnected', (e) => console.warn('[Webphone] WebSocket disconnected:', e));
        
        this.ua.on('registered', () => {
            console.log(`[Webphone] Extension ${this.extension} registered successfully!`);
            if (this.onStatusChange) this.onStatusChange('READY');
        });

        this.ua.on('registrationFailed', (e) => {
            console.error('[Webphone] SIP Registration failed:', e.cause);
            if (this.onStatusChange) this.onStatusChange('REGISTRATION_FAILED', e.cause);
        });

        // 4. Inbound Call Event
        this.ua.on('newRTCSession', (data) => {
            const session = data.session;

            if (session.direction === 'incoming') {
                this._handleIncomingCall(session);
            }
        });

        this.ua.start();
    }

    // Dial Outbound Call
    makeCall(destinationNumber) {
        if (!this.ua || !this.ua.isRegistered()) {
            alert('Phone is not registered to OmniPBX.');
            return;
        }

        const target = `sip:${destinationNumber}@${this.sipDomain}`;
        const eventHandlers = {
            progress: () => {
                console.log('[Webphone] Ringing...');
                if (this.onStatusChange) this.onStatusChange('RINGING');
            },
            failed: (e) => {
                console.warn('[Webphone] Call failed:', e.cause);
                this.currentSession = null;
                if (this.onStatusChange) this.onStatusChange('FAILED', e.cause);
            },
            confirmed: () => {
                console.log('[Webphone] Call connected / active.');
                if (this.onStatusChange) this.onStatusChange('IN_CALL');
            },
            ended: () => {
                console.log('[Webphone] Call hung up.');
                this.currentSession = null;
                if (this.onStatusChange) this.onStatusChange('IDLE');
            }
        };

        const options = {
            eventHandlers: eventHandlers,
            mediaConstraints: { audio: true, video: false },
            rtcOfferConstraints: { offerToReceiveAudio: true, offerToReceiveVideo: false },
            pcConfig: {
                iceServers: [{ urls: [this.stunServer] }]
            }
        };

        this.currentSession = this.ua.call(target, options);
        this._bindSessionMedia(this.currentSession);
    }

    // Inbound Call Handler
    _handleIncomingCall(session) {
        this.currentSession = session;
        const callerNumber = session.remote_identity.uri.user;
        const callerName = session.remote_identity.display_name || callerNumber;

        console.log(`[Webphone] Incoming call from: ${callerName} (${callerNumber})`);
        if (this.onIncomingCall) this.onIncomingCall(callerNumber, callerName);

        session.on('ended', () => {
            this.currentSession = null;
            if (this.onStatusChange) this.onStatusChange('IDLE');
        });
        session.on('failed', () => {
            this.currentSession = null;
            if (this.onStatusChange) this.onStatusChange('IDLE');
        });
        session.on('confirmed', () => {
            console.log('[Webphone] Inbound call answered.');
            if (this.onStatusChange) this.onStatusChange('IN_CALL');
        });

        this._bindSessionMedia(session);
    }

    // Answer incoming call
    answerCall() {
        if (!this.currentSession) return;
        this.currentSession.answer({
            mediaConstraints: { audio: true, video: false },
            pcConfig: {
                iceServers: [{ urls: [this.stunServer] }]
            }
        });
    }

    // Hangup or reject
    hangupCall() {
        if (this.currentSession) {
            this.currentSession.terminate();
            this.currentSession = null;
        }
    }

    // Send DTMF (Keypad 0-9, *, #)
    sendDTMF(digit) {
        if (this.currentSession) {
            this.currentSession.sendDTMF(digit);
        }
    }

    // Mute / Unmute Microphone
    toggleMute(mute) {
        if (!this.currentSession) return;
        mute ? this.currentSession.mute({ audio: true }) : this.currentSession.unmute({ audio: true });
    }

    // Hold / Unhold Call
    toggleHold(hold) {
        if (!this.currentSession) return;
        hold ? this.currentSession.hold() : this.currentSession.unhold();
    }

    // Bind WebRTC Remote Audio Stream to <audio> tag
    _bindSessionMedia(session) {
        session.on('peerconnection', (data) => {
            const pc = data.peerconnection;
            pc.addEventListener('track', (event) => {
                if (this.remoteAudio && event.streams && event.streams[0]) {
                    this.remoteAudio.srcObject = event.streams[0];
                    this.remoteAudio.play().catch(e => console.log('Audio autoplay prompt:', e));
                }
            });
        });
    }
}
```

#### How to Initialize in Your CRM
```javascript
const phone = new OmniWebphone({
    serverHost: '192.168.8.53:8444',
    extension: '101',
    password: 'agent_sip_password_here'
});

phone.onStatusChange = (status, detail) => {
    console.log("Phone status:", status, detail);
    document.getElementById('phoneStatusLabel').innerText = status;
};

phone.onIncomingCall = (number, name) => {
    if (confirm(`Incoming call from ${name} (${number}). Answer?`)) {
        phone.answerCall();
    } else {
        phone.hangupCall();
    }
};

phone.init();
```

---

## 4. Real-Time CRM Events WebSocket (`/ws/crm`)

The CRM Telephony WebSocket provides instant, push-based call activity notifications directly to your frontend or backend server.

### Connecting with API Key
Browser JavaScript cannot send custom HTTP headers during standard WebSocket handshakes. Pass the API Key in the query parameter:
```text
wss://192.168.8.53:8444/ws/crm?api_key=YOUR_OMNIPBX_API_KEY
```
*(Backend clients like Node.js, Python, or Go may also send the header `X-API-Key: YOUR_OMNIPBX_API_KEY`)*.

### Event Lifecycle & Payload Examples
The WebSocket server sends heartbeat messages every 25 seconds:
```json
{"type": "heartbeat", "source": "omnipbx"}
```

When calls occur, messages have `type: "call_event"`:
```json
{
  "type": "call_event",
  "source": "omnipbx",
  "data": {
    "event": "call.ringing",
    "event_id": "call.ringing|1740000000.12",
    "direction": "inbound",
    "caller": "01712345678",
    "callee": "101",
    "agent_extension": "101",
    "trunk": "my_sip_trunk",
    "uniqueid": "1740000000.12",
    "linkedid": "1740000000.12",
    "status": "ringing",
    "timestamp": "2026-11-06T10:30:00+00:00"
  }
}
```

#### Supported Event Names (`data.event`):
| Event | Trigger Description |
| :--- | :--- |
| `call.ringing` | Customer call is ringing on an agent's phone. Trigger screen pop here. |
| `call.dialing` | Outbound call is dialing destination. |
| `call.answered` | Call connected. Agent and customer are speaking. |
| `call.dial_ended` | Dial attempt ended without answer (busy, no answer, cancelled). |
| `call.hangup` | Call terminated and completed. Save/close screen popup. |

### Complete JavaScript Screen-Pop / Popup Handler
```javascript
class OmniCrmEventListener {
    constructor(serverHost, apiKey, currentAgentExtension) {
        this.serverHost = serverHost || '192.168.8.53:8444';
        this.apiKey = apiKey;
        this.agentExtension = String(currentAgentExtension).trim();
        this.ws = null;
        this.reconnectTimer = null;
    }

    connect() {
        const url = `wss://${this.serverHost}/ws/crm?api_key=${encodeURIComponent(this.apiKey)}`;
        this.ws = new WebSocket(url);

        this.ws.onopen = () => {
            console.log('[CRM Event Stream] Connected to live telephony feed.');
            clearTimeout(this.reconnectTimer);
        };

        this.ws.onmessage = (event) => {
            try {
                const message = JSON.parse(event.data);
                if (message.type === 'heartbeat') return;

                if (message.type === 'call_event' && message.data) {
                    this._dispatchCallEvent(message.data);
                }
            } catch (err) {
                console.error('[CRM Event Stream] Parsing error:', err);
            }
        };

        this.ws.onclose = (event) => {
            if (event.code === 4401) {
                console.error('[CRM Event Stream] Unauthorized: Invalid OmniPBX API Key.');
                return;
            }
            console.warn('[CRM Event Stream] Closed. Reconnecting in 3s...');
            this.reconnectTimer = setTimeout(() => this.connect(), 3000);
        };

        this.ws.onerror = (err) => {
            console.error('[CRM Event Stream] Socket error. (Ensure SSL accepted if IP deployment):', err);
        };
    }

    _dispatchCallEvent(call) {
        // Only trigger popups for the currently logged-in agent (or all if supervisor)
        if (call.agent_extension && call.agent_extension !== this.agentExtension) {
            return;
        }

        switch (call.event) {
            case 'call.ringing':
                console.log(`[Screen-Pop] Inbound call from ${call.caller} on extension ${call.agent_extension}`);
                this.onIncomingCallPopup({
                    caller: call.caller,
                    callee: call.callee,
                    linkedid: call.linkedid,
                    direction: call.direction,
                    trunk: call.trunk
                });
                break;

            case 'call.answered':
                console.log(`[Call Answered] Call linkedid: ${call.linkedid}`);
                this.onCallAnswered(call.linkedid);
                break;

            case 'call.hangup':
                console.log(`[Call Hangup] Call linkedid: ${call.linkedid}`);
                this.onCallHangup(call.linkedid);
                break;
        }
    }

    // Callbacks to be implemented by CRM UI
    onIncomingCallPopup(callInfo) {
        // e.g. Open modal, search customer by callInfo.caller, display customer info
        alert(`Incoming Call: ${callInfo.caller}\nSearch Customer in CRM...`);
    }

    onCallAnswered(linkedid) {
        // e.g. Start call duration timer in UI
    }

    onCallHangup(linkedid) {
        // e.g. Close popup or display call notes dialog
    }
}
```

---

## 5. OmniPBX REST API (`/crm-api`)

All REST API requests require the header:
```http
X-API-Key: YOUR_OMNIPBX_API_KEY
```

### 1. Click-to-Call (Desk Phone / Webphone Originate)
Triggers an immediate originate request. OmniPBX first rings the agent's extension; as soon as the agent answers, it dials the customer destination.

* **Endpoint:** `POST https://192.168.8.53:8444/crm-api/click-to-call`  
  *(Alternative alias: `POST /crm-api/originate`)*
* **Headers:**  
  `Content-Type: application/json`  
  `X-API-Key: YOUR_OMNIPBX_API_KEY`
* **Request Body:**
  ```json
  {
    "extension": "101",
    "destination": "01712345678",
    "caller_id": "Sales Department <01712345678>"
  }
  ```
* **Success Response (200 OK):**
  ```json
  {
    "status": "ok",
    "message": "Calling extension 101 to connect to 01712345678."
  }
  ```

---

### 2. Auto-Fetch Agent WebRTC Config
Allows CRM applications to auto-provision an agent's softphone without hardcoding SIP secrets on the client.

* **Endpoint:** `GET https://192.168.8.53:8444/crm-api/extensions/{extension}/webphone-config`
* **Response (200 OK):**
  ```json
  {
    "status": "ok",
    "config": {
      "extension": "101",
      "display_name": "Sales Agent 1",
      "secret": "sip_secret_password",
      "sip_domain": "192.168.8.53",
      "websocket_url": "wss://192.168.8.53:8444/ws",
      "webrtc_ready": true,
      "ice_servers": [
        { "urls": "stun:stun.l.google.com:19302" }
      ]
    }
  }
  ```

---

### 3. Pull Historical Call Logs
Pull sanitized call records with date filtering, direction, and duration:

* **Endpoint:** `GET https://192.168.8.53:8444/crm-api/call-logs?range=7d&limit=250`
* **Query Parameters:**
  * `range`: `today`, `yesterday`, `7d`, `30d`, or custom `date_from` & `date_to` (`YYYY-MM-DD`).
  * `direction`: `all`, `inbound`, `outbound`, `internal`.
  * `search`: Phone number or agent extension filter.
  * `limit`: Number of records (default: 250).
* **Response (200 OK):**
  ```json
  {
    "status": "ok",
    "count": 1,
    "records": [
      {
        "linkedid": "1740000000.12",
        "uniqueid": "1740000000.12",
        "calldate": "2026-11-06 14:15:20",
        "direction": "inbound",
        "caller": "01712345678",
        "callee": "101",
        "agent_extension": "101",
        "disposition": "ANSWERED",
        "duration": 75,
        "billsec": 62,
        "recordingfile": "20261106-141520-101-01712345678.wav"
      }
    ]
  }
  ```

---

### 4. Download / Stream Call Audio Recording
* **Endpoint:** `GET https://192.168.8.53:8444/crm-api/call-recordings/{recordingfile}`
* **Response:** Returns `audio/wav` binary stream directly playable inside HTML5 `<audio src="...">` or downloadable.

---

### 5. Manage Callbacks & Follow-ups
* **List Missed Callbacks:** `GET https://192.168.8.53:8444/crm-api/callbacks?open_only=true`
* **Resolve / Complete Callback:**  
  `POST https://192.168.8.53:8444/crm-api/callbacks/{linkedid}`
  ```json
  {
    "completed": true,
    "callback_number": "01712345678",
    "note": "Agent called back and confirmed order."
  }
  ```

---

## 6. Webhook Push Receiver (OmniPBX &rarr; CRM)

If you prefer OmniPBX to push call logs automatically to your backend server upon call completion, configure your receiver URLs in the OmniPBX admin interface.

### Call-Log Webhook Payload
OmniPBX sends an HTTP `POST` request with header `X-API-Key: YOUR_WEBHOOK_KEY`:
```json
{
  "source": "omnipbx",
  "hostname": "omnipbx-prod",
  "entity": "call_logs",
  "generated_at": "2026-11-06 14:30:00",
  "count": 1,
  "records": [
    {
      "linkedid": "1740000000.12",
      "uniqueid": "1740000000.12",
      "calldate": "2026-11-06 14:28:10",
      "direction": "inbound",
      "caller": "01712345678",
      "callee": "101",
      "agent_extension": "101",
      "disposition": "ANSWERED",
      "duration": 110,
      "billsec": 95,
      "recordingfile": "20261106-142810-101-01712345678.wav"
    }
  ]
}
```

### Backend Controller Verification

#### PHP / Laravel Example:
```php
namespace App\Http\Controllers;

use Illuminate\Http\Request;
use App\Models\CrmCallLog;

class OmniPbxWebhookController extends Controller
{
    public function receiveCallLogs(Request $request)
    {
        // 1. Verify shared secret key
        $expectedKey = config('services.omnipbx.webhook_key');
        if (!hash_equals($expectedKey, (string)$request->header('X-API-Key'))) {
            return response()->json(['error' => 'Unauthorized'], 401);
        }

        // 2. Process records
        $records = $request->input('records', []);
        foreach ($records as $row) {
            CrmCallLog::updateOrCreate(
                ['linkedid' => $row['linkedid']],
                [
                    'uniqueid'        => $row['uniqueid'],
                    'caller'          => $row['caller'],
                    'callee'          => $row['callee'],
                    'agent_extension' => $row['agent_extension'] ?? $row['callee'],
                    'direction'       => $row['direction'],
                    'disposition'     => $row['disposition'],
                    'duration'        => (int)($row['duration'] ?? 0),
                    'billsec'         => (int)($row['billsec'] ?? 0),
                    'recordingfile'   => $row['recordingfile'] ?? null,
                    'call_at'         => $row['calldate'] ?? now(),
                ]
            );
        }

        return response()->json(['status' => 'success', 'saved' => count($records)]);
    }
}
```

#### Node.js / Express Example:
```javascript
app.post('/api/crm/call-logs', (req, res) => {
    const apiKey = req.headers['x-api-key'];
    if (apiKey !== process.env.OMNIPBX_WEBHOOK_KEY) {
        return res.status(401).json({ error: 'Unauthorized' });
    }

    const { records } = req.body;
    console.log(`Received ${records.length} call logs from OmniPBX.`);
    // Save records to your CRM database...
    res.json({ status: 'ok' });
});
```

---

## 7. Agent Extension Mapping Rules

1. **Extension Identifier**: Standard numeric strings such as `101`, `102`, `103`, or `1001`, `1002`.
2. **SIP Username**: In OmniPBX, **SIP Username is ALWAYS identical to the Extension number**. Developers should never require users to input a separate username.
3. **Transport Requirement**: In OmniPBX Extensions Manager, the extension's Phone Type / Transport **must be set to Webphone (`transport-wss`)**. Normal desktop IP phones use UDP/TCP; browser-based softphones must have `transport-wss`.
4. **SIP Realm / Domain**: Set to the host portion of OmniPBX (e.g. `192.168.8.53`).

---

## 8. Troubleshooting & Common Integration Traps

| Problem | Root Cause | Solution |
| :--- | :--- | :--- |
| **WebSocket connects to port 8089 and fails immediately** | 8089 is Asterisk's internal container port and is firewalled or untrusted. | Connect to port **8444** (`wss://192.168.8.53:8444/ws`). Caddy securely proxies it to Asterisk. |
| **`WebSocket connection failed` with no error message** | Self-signed SSL certificate on IP deployment not accepted by browser. | Open `https://192.168.8.53:8444` in a new tab once and click "Advanced &rarr; Proceed (unsafe)". |
| **Inbound calls connect but no audio is heard (One-way audio)** | Missing remote audio binding or STUN server block. | 1. Ensure `<audio id="remoteAudio" autoplay></audio>` exists.<br>2. Add Google STUN: `stun:stun.l.google.com:19302`.<br>3. Check browser microphone permissions. |
| **CRM WebSocket `/ws/crm` closes with code 4401** | Missing or invalid API key. | Pass `?api_key=YOUR_OMNIPBX_API_KEY` in query parameter or send `X-API-Key` header. |
| **Mixed Content warning in browser console** | CRM is served over `https://` but tried to connect to insecure `ws://`. | Always use `wss://` (secure WebSocket) when the host page is on `https://`. |

---
*Generated for OmniPBX Telephony System. Compatible with Asterisk 20+ PJSIP WebRTC and FastAPI.*

