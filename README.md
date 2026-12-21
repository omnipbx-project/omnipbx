# OmniPBX

**Version:** `0.1.9`

OmniPBX is a portable business PBX platform built with **FastAPI**, **Asterisk 22**, **PostgreSQL**, **Docker Compose**, **Caddy**, and **coturn**. It provides a modern web admin panel for managing extensions, SIP trunks, call routing, IVRs, queues, ring groups, voicemail, recordings, live monitoring, call quality, network security, WebRTC softphones, and third-party CRM/ERP integrations.

---

## Key Features

- **Core PBX Management** — Extensions/users, SIP trunks, inbound routes, outbound call routing, working hours, IVRs, queues, ring groups, voicemail, and welcome messages.
- **WebRTC Softphone & Provisioning** — Browser-ready WSS SIP configuration (`transport-wss`), DND toggle, ICE/STUN/TURN via coturn, and explicit **PJSIP `allow_transfer = yes`** for blind & warm/attended SIP `REFER` transfers.
- **Live Overview & Supervisor Controls** — Real-time active calls & extension presence via AMI (`live_event_hub`), plus **ChanSpy** (Listen / Whisper / Barge).
- **Multi-Client CRM / ERP API (`/api/v1/erp/*`)** — Built for low server load with up to **10 third-party CRM/ERP clients**:
  - Mandatory `X-API-Key` authentication (optional `X-API-Username`), key generation, rotation, expiry, enable/disable, delete, and Admin UI at `/erp-integration`.
  - **Active Calls & Extension Status** from in-memory cached snapshot with `ETag` / `304 Not Modified`, `stale` flag, summary blocks, and per-client rate limiting.
  - **Zero-Missed-Call Guarantee** via incremental background rollup (`erp_missed_calls`) capturing unanswered inbound calls (`no_answer`, `busy`, `dnd_or_offline`, `queue_abandoned`, `ivr_abandoned`, `after_hours`, `voicemail`, `failed`), repeat-caller grouping & priority, claim/resolve/bulk-resolve workflow with `409 Conflict` protection, `Idempotency-Key`, and **auto-resolve on answered callback**.
  - **CDR & Call Recordings** with cursor pagination, `.wav` streaming/download, HTTP `Range` (`206 Partial Content`) seek support, and **short-lived HMAC Signed URLs** (`5 min` default).
  - **ChanSpy API** (`listen`, `whisper`, `barge`) with per-client supervisor allowlist, self-spy blocking, and audit logs.
- **Call Quality & Network Manager** — Quality metrics UI (`/call-quality`), dynamic host IP sync & network management (`/network`), host agent (`host-agent/`), and security controls.
- **Auto Dialer & Lead Management** — Campaign dialing worker and lead management views.
- **Call Logs, Follow Up, Recordings & Reports** — Searchable CDR history, callback worklist, WAV recording browser, analytics reports, and audit logs.
- **Operations & Recovery** — System status checks, embedded web terminal (`xterm.js`), backup & restore, admin accounts with role/feature permissions, and setup wizard.

---

## Quick Start

### Production Install

```bash
curl -fsSL https://omnipbx.techseba.com | sudo bash
```

### Local Development

```bash
cd deploy
docker compose -f compose.yaml -f compose.dev.yaml up --build
```

### Restart Running App

```bash
docker restart omnipbx-app
```

### Run Tests

```bash
.venv/bin/pytest tests/test_erp_api.py -v
```

### Control CLI

```bash
omnipbx check-update
sudo omnipbx update
omnipbx restart
omnipbx unlock
```

---

## Architecture

The Docker Compose stack (`deploy/compose.yaml`) runs four services:

| Service | Purpose |
| --- | --- |
| `app` | FastAPI web app, Asterisk 22, AMI live event hub, background workers, config generator |
| `postgres` | PostgreSQL 18 storing users, routing, CDR/CEL (`cdr_raw`, `cel_raw`), ERP API state, and settings |
| `caddy` | HTTP/HTTPS reverse proxy, TLS termination, and `/ws` WebSocket proxy |
| `turn` | coturn STUN/TURN server for WebRTC ICE media relay across NAT/WAN |

### Startup Lifecycle (`apps/app/app/main.py`)

1. Initializes database schemas (`initialize_schema()`, `ensure_network_schema()`, `ensure_call_quality_schema()`, `ensure_erp_schema()`).
2. Syncs dynamic host IP and generates Asterisk PJSIP/dialplan configuration (`sync_asterisk_config()`).
3. Generates and writes the runtime Caddyfile.
4. Starts background workers: network sync, AMI `live_event_hub`, auto dialer, and incremental ERP missed-call sync.

---

## CRM / ERP Integration API (`/api/v1/erp`)

Manage up to **10 clients** in the Admin UI at **`/erp-integration`** (**CRM / ERP API**).

### Authentication

Every request requires:

```http
X-API-Key: omni_...
```

Optional extra check:

```http
X-API-Username: carenet_erp
```

### Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/v1/erp/health` | Verify API key and client info |
| `GET` | `/api/v1/erp/calls/active` | Active calls from cached snapshot (`ext`, `direction`, `state`, `ETag/304`) |
| `GET` | `/api/v1/erp/extensions/status` | Extension presence (`ext`, `status`, `ETag/304`) |
| `GET` | `/api/v1/erp/calls/missed` | Zero-missed-call list (`status`, `ext`, `priority`, `since`, `updated_since`, `search`, `cursor`, `limit`, `ETag/304`) |
| `GET` | `/api/v1/erp/calls/missed/{id}` | Single missed call details |
| `POST` | `/api/v1/erp/calls/missed/{id}/claim` | Claim callback (`agent_ext`, `409 Conflict` if already claimed/closed, `Idempotency-Key`) |
| `POST` | `/api/v1/erp/calls/missed/{id}/resolve` | Resolve, dismiss, or reopen (`resolved_by_ext`, `status`, `note`, `Idempotency-Key`) |
| `POST` | `/api/v1/erp/calls/missed/bulk-resolve` | Bulk resolve up to 50 missed calls |
| `GET` | `/api/v1/erp/cdr` | CDR logs & recording metadata (`start_date`, `end_date`, `updated_since`, `ext`, `phone`, `direction`, `disposition`, `has_recording`, `cursor`, `limit`, `ETag/304`) |
| `GET` | `/api/v1/erp/recordings/{id}/signed-url` | Generate short-lived HMAC-signed `stream_url` and `download_url` (default 300s, max 900s) |
| `GET` | `/api/v1/erp/recordings/{id}/stream` | Stream `.wav` with HTTP `Range` (`206 Partial Content`) via signed URL or `X-API-Key` |
| `GET` | `/api/v1/erp/recordings/{id}/download` | Download `.wav` via signed URL or `X-API-Key` |
| `POST` | `/api/v1/erp/calls/spy` | ChanSpy (`supervisor_ext`, `target_channel` or `target_ext`, `mode`: `listen` \| `whisper` \| `barge`) |

### Quick Test

```bash
curl -k -H "X-API-Key: YOUR_API_KEY" \
  https://192.168.11.253/api/v1/erp/health
```

> **Note on Legacy CRM Features:** The older `api_push` / `crm_api` routers, `/crm-integration` UI, and `/ws/crm` WebSocket are currently disabled in `apps/app/app/main.py` in favor of `/api/v1/erp/*` and `/erp-integration`. Their database tables and source files remain intact for reference.

---

## Project Layout

| Path | Purpose |
| --- | --- |
| `apps/app/app/main.py` | FastAPI app, lifespan startup/shutdown, middleware, router registration |
| `apps/app/app/web.py` | Jinja renderer, sidebar navigation (`NAV_SECTIONS`), topbar context |
| `apps/app/app/core/` | Environment settings (`OMNIPBX_*`) and database schema initialization |
| `apps/app/app/features/` | Feature routers (`erp_api`, `extensions`, `trunks`, `inbound`, `ivrs`, `queues`, `ring_groups`, `call_routing`, `call_logs`, `callbacks`, `call_records`, `call_quality`, `network`, `live_overview`, `softphone`, `auto_dialer`, `welcome_messages`, `working_hours`, `settings`, `status`, `admin_accounts`, `audit_log`, `backup_restore`, `auth`, `setup`, `dashboard`) |
| `apps/app/app/services/` | Business logic, Asterisk config rendering, ERP integration, AMI events, auth, permissions, security, reports |
| `apps/app/app/templates/` | Jinja HTML templates (shared shell in `base.html`) |
| `apps/app/app/static/` | CSS, JavaScript, and vendor assets (`xterm.js`, `sip-simple-user.min.js`) |
| `apps/app/asterisk-config/` | Base Asterisk config copied into image (generated output written to `/etc/asterisk/generated`) |
| `deploy/` | Docker Compose files, Caddy bootstrap, PostgreSQL init SQL, runtime mounts |
| `host-agent/` | Host-level install scripts and `omnipbx_host_agent.py` |
| `scripts/` | Install, update, and CLI helper scripts |
| `tests/` | Automated Python tests (`pytest` / `unittest`) |
| `docs/` | Developer guides and reference documentation |

---

## Documentation

- [Complete Code Reference](docs/OMNIPBX_COMPLETE_CODE_REFERENCE.md)
- [Webphone Developer Guide](docs/webphone-developer-guide.md)
- [Legacy Laravel CRM Notes](docs/laravel-crm-integration.md)

---

## WebRTC / SSL Note

On local IP deployments (`https://192.168.11.253`), Caddy issues a short-lived local self-signed certificate. If a browser shows a WebSocket error for `wss://<host>/ws`, open `https://<host>/ws` in a tab and accept the certificate once (or install Caddy's root CA on client machines). For production deployments, use a domain name with a trusted SSL certificate (e.g., Let's Encrypt) and configure public STUN/TURN credentials.

---

## CI / Docker Releases

Pushing to `main` or creating a `v*` tag triggers `.github/workflows/docker-publish.yml`, which validates Python syntax and Docker Compose files, then builds and publishes the Docker image tagged with the version in `VERSION` and `latest`.
