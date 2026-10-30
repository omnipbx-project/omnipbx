# OmniPBX Complete Build, Structure, and Architecture Guide

This guide explains how to take OmniPBX from an empty server to a working
business phone system and how the source code is organized. It is written for
someone who may never have used Linux, Docker, Asterisk, FastAPI, or PostgreSQL.

It documents repository version 0.1.8. The checked-in source is the final
authority if this guide and a later software version differ.

> **Important:** A PBX connects to real telephone services. Test with internal
> extensions before connecting a paid SIP trunk. Use strong, unique passwords.
> Do not expose SIP or the admin panel to the internet until the firewall,
> HTTPS, backups, and provider restrictions are configured.

## 1. Choose your path

| Goal | Start here |
| --- | --- |
| Install a working PBX without coding | [Part A: Beginner installation](#part-a-beginner-installation) |
| Run and change OmniPBX as a developer | [Part B: Local development](#part-b-local-development) |
| Understand or recreate it from an empty folder | [Part C: Build it from nothing](#part-c-build-it-from-nothing) |

The supported production approach uses the installer. Part C explains the
construction order and important code/configuration, but does not ask a beginner
to retype the whole application. Copying the repository is safer than copying
hundreds of source fragments from a document.

## 2. Plain-English glossary

| Word | Meaning in OmniPBX |
| --- | --- |
| PBX | The phone-system brain that connects extensions and outside lines. |
| Extension | A short internal phone number such as 1001. |
| SIP | Signaling used to register phones and begin/end calls. |
| RTP | The live audio/video packets of a call. |
| Trunk | A connection between OmniPBX and a telephone/SIP provider. |
| DID | A public telephone number delivered by a trunk. |
| IVR | A menu such as “Press 1 for Sales.” |
| Queue | A waiting line that distributes callers to agents. |
| Asterisk | The telephony engine that registers phones and processes calls. |
| FastAPI | The Python web application behind the admin panel and APIs. |
| PostgreSQL | The database containing users, rules, settings, and call data. |
| Caddy | The front door for HTTP/HTTPS and automatic certificates. |
| coturn | A relay that helps browser phones work through NAT/firewalls. |
| Docker | Runs each major component in an isolated container. |
| Compose | Starts the four containers with matching configuration. |
| AMI | Asterisk Manager Interface, used for live events and call actions. |
| CDR/CEL | Call summaries and detailed call events stored in PostgreSQL. |

## 3. What OmniPBX contains

- First-run setup, HTTPS, company, and network settings
- Admin, read-only, supervisor, and extension-user access controls
- SIP extensions, desktop phones, browser webphone, and DND
- SIP trunks, inbound routes, internal and outbound call routing
- Ring groups, queues, IVRs, voicemail, welcome messages, and working hours
- Call recording, logs, records, reports, and callback follow-up
- Live calls, device status, supervisor actions, and diagnostics
- Auto-dialer campaigns and lead import
- CRM pull APIs, API push, real-time events, and screen-pop events
- SMTP password reset, audit log, bans, and security rules
- Configuration backup/restore and git/Docker image updates

# Part A: Beginner installation

## 4. What you need

Use a dedicated physical computer, virtual machine, or cloud server. The
installer automatically installs Docker on Ubuntu and Debian. A practical
small-office starting point is 2 CPU cores, 4 GB RAM, and 20 GB free disk;
recordings can require much more. These are recommendations, not enforced
application limits.

Have these ready:

1. An Ubuntu or Debian server and a user that can run sudo.
2. A stable office-network IP, or a public static IP for cloud use.
3. Internet access during installation.
4. A domain such as pbx.example.com for public production use.
5. Router/firewall administrator access.
6. Provider host, username, password, DID, codecs, and IP restrictions if
   outside calling is required.
7. Two phones or computers for testing two extensions.

For a public domain, create its DNS A record pointing to the public server IP
before selecting public HTTPS in the setup wizard.

## 5. Network ports

The installer checks for conflicts and may select another port.

| Default | Protocol | Purpose | Required access |
| --- | --- | --- | --- |
| 18000 | TCP | Direct setup/application port | Administrator/LAN |
| 80 | TCP | HTTP redirect and certificate validation | Web users/internet in public mode |
| 443 | TCP | Admin UI, APIs, and webphone WebSocket | Web users |
| 5060 | UDP | SIP phone/trunk signaling | Phones and SIP provider |
| 10000-10100 | UDP | Asterisk RTP media | Phones and SIP provider |
| 3478 | TCP + UDP | TURN connection | Browser-phone users |
| 49160-49200 | UDP | TURN relay media | Browser-phone users |
| 8089 | TCP | Asterisk secure WebSocket | Normally reached through Caddy at /ws |

If the server is behind a router, forward only what the chosen deployment
requires. For LAN-only use, do not forward these from the public internet. The
installer configures an existing ufw or firewalld host firewall, but the router
or cloud firewall is still your responsibility.

## 6. Install on a clean server

### Step 1: Open a terminal

For a remote server, use the SSH command supplied by the host:

~~~bash
ssh your-user@SERVER_IP
~~~

### Step 2: Install curl if needed

~~~bash
sudo apt update
sudo apt install -y curl
~~~

### Step 3: Optional safe preview

The dry run performs checks and creates temporary example artifacts. It does
not change /opt, create a systemd service, or start containers.

~~~bash
curl -fsSL https://omnipbx.techseba.com -o /tmp/omnipbx-install.sh
sudo bash /tmp/omnipbx-install.sh --dry-run
~~~

### Step 4: Run the installer

The shortest official command is:

~~~bash
curl -fsSL https://omnipbx.techseba.com | sudo bash
~~~

Direct repository fallback:

~~~bash
curl -fsSL https://raw.githubusercontent.com/omnipbx-project/omnipbx/main/scripts/install.sh | sudo bash
~~~

For an auditable install, download, read, and then execute the script:

~~~bash
curl -fsSL https://omnipbx.techseba.com -o /tmp/omnipbx-install.sh
less /tmp/omnipbx-install.sh
sudo bash /tmp/omnipbx-install.sh
~~~

Press q to leave the viewer.

### Step 5: What the installer changes

The installer:

1. Requires root and detects the OS and server IP.
2. Tests internet access and recommends office or public-server mode.
3. Installs Docker and Compose on Ubuntu/Debian if missing.
4. Merges userland-proxy=false into /etc/docker/daemon.json and may restart
   Docker. This preserves the UDP source port Asterisk needs and avoids the
   common answered-call disconnect after about 32 seconds.
5. Finds free web, HTTP, HTTPS, SIP, and RTP ports.
6. Opens them in an existing ufw or firewalld firewall.
7. Clones or copies the project to /opt/omnipbx.
8. Generates PostgreSQL and TURN secrets in /opt/omnipbx/deploy/.env.
9. Records checks in deploy/runtime/host-preflight.json.
10. Pulls app, PostgreSQL, Caddy, and coturn images.
11. Creates and enables /etc/systemd/system/omnipbx.service.
12. Starts all four containers and waits for the setup page.
13. Installs the omnipbx and omnipbxctl commands.

### Step 6: Open setup

The installer prints a URL like:

~~~text
http://192.168.1.50:18000/setup
~~~

Open that exact URL from a browser on the same network.

## 7. Complete the setup wizard

### 7.1 Company and locale

- Enter the company name.
- Select country and dialing region.
- Use the business timezone, for example Asia/Dhaka.
- Select the preferred default language.

### 7.2 Deployment mode

- **Office or Home PBX:** private LAN.
- **Public Internet or Cloud:** public/cloud server.
- **Advanced Network:** custom network plan.

### 7.3 Access and HTTPS

- **Public Domain:** recommended for internet use. DNS must already point to
  this server. Caddy obtains and renews the certificate.
- **Private Office Network:** Caddy creates an internal certificate. Download
  /setup/internal-ca.crt and trust it on devices that use the webphone.
- **Bring Your Own Certificate:** upload a PEM full chain and matching private
  key.

For NAT, enter the public host and local networks accurately. Wrong NAT
information commonly produces one-way or silent audio.

### 7.4 Administrator and first extension

Create:

- A unique admin username
- A long admin password kept in a password manager
- A working recovery email
- A first extension such as 1000 or 10000
- A separate, strong SIP secret for that extension

The wizard saves system settings, hashes the admin password, creates session
secrets, creates the first extension, writes Asterisk configuration, reloads
Asterisk, and rewrites the Caddy configuration.

## 8. Prove internal calling first

### Step 1: Create two users

Open **Users** and create:

| Field | First phone | Second phone |
| --- | --- | --- |
| Extension | 1001 | 1002 |
| Name | Alice | Bob |
| Transport | UDP phone or WSS webphone | UDP phone or WSS webphone |
| SIP password | Strong unique value | Different strong value |
| Codecs | ulaw,alaw,opus | ulaw,alaw,opus |

For browser calling, enable **Softphone/Webphone** settings and use WSS.

### Step 2: Register devices

For a SIP phone enter:

~~~text
SIP server/domain: PBX_IP_OR_DOMAIN
SIP port:          5060 (or the installer-selected port)
Username:          1001
Authorization ID:  1001
Password:          the 1001 SIP password
Transport:         UDP
~~~

Repeat for 1002. Never reuse the web administrator password as a SIP password.

### Step 3: Make the first call

1. Confirm both devices show online.
2. Dial 1002 from 1001.
3. Answer and confirm two-way audio.
4. Dial 1001 from 1002.
5. Check **Live Overview** and **Call Logs**.

If signaling works but audio does not, investigate RTP, NAT, and firewall
settings rather than the extension password.

## 9. Connect outside telephone service

### Step 1: Create a trunk

Open **Trunks** and enter the provider-supplied:

- Unique name, for example provider_main
- Provider host/IP
- Username and password when registration is required
- Main public number/DID
- Transport and codecs
- Match IP for IP-authenticated inbound calls
- Prefix/strip behavior when required

Use **Test Connection**. Some IP-authenticated trunks do not register; that may
be normal if the provider expects traffic only from your static IP.

### Step 2: Create outbound routing

In **Call Routing**, create a rule that matches how users dial numbers. Select
the trunk, digit manipulation, permissions, and optional recording. Test a
non-premium destination first.

### Step 3: Create inbound routing

First create a destination: extension, ring group, queue, IVR, voicemail, or
announcement. Then open **Inbound Routes**, match the trunk/DID, and select that
destination. Add working hours and welcome messages only after the direct route
works.

### Step 4: Test

Test inbound answered, inbound missed, outbound answered, and outbound rejected
calls. Confirm audio, caller ID, duration, result, and recording playback.

## 10. Recommended go-live order

1. Finish setup and HTTPS.
2. Prove two-extension internal calls.
3. Prove two-way audio through the actual NAT/firewall.
4. Add one trunk and prove outbound calling.
5. Route one DID directly and prove inbound calling.
6. Add ring groups/queues and agent membership.
7. Add IVR, announcements, MOH, and voicemail.
8. Add working and after-hours behavior.
9. Enable recording only with legally required notice/consent.
10. Configure SMTP, permissions, backups, and monitoring.
11. Rehearse failures and a restore before launch.

# Part B: Local development

## 11. Run source locally

Install Git, Docker Engine, and Compose v2:

~~~bash
git clone https://github.com/omnipbx-project/omnipbx.git
cd omnipbx/deploy
cp .env.example .env
~~~

Edit .env and replace every change-me. A complete development example:

~~~dotenv
COMPOSE_PROJECT_NAME=omnipbx
ASTERISK_VERSION=22.9.0
OMNIPBX_APP_IMAGE=saroarsabbir/omnipbx
OMNIPBX_APP_VERSION=0.1.8-dev
OMNIPBX_WEB_PORT=18000
OMNIPBX_PUBLIC_HTTP_PORT=80
OMNIPBX_PUBLIC_HTTPS_PORT=443
POSTGRES_DB=omnipbx
POSTGRES_USER=omnipbx
POSTGRES_PASSWORD=REPLACE_WITH_A_LONG_RANDOM_SECRET
ASTERISK_SIP_PORT=5060
ASTERISK_RTP_START=10000
ASTERISK_RTP_END=10100
OMNIPBX_TURN_PORT=3478
OMNIPBX_TURN_MIN_PORT=49160
OMNIPBX_TURN_MAX_PORT=49200
OMNIPBX_TURN_USERNAME=omnipbx
OMNIPBX_TURN_CREDENTIAL=REPLACE_WITH_ANOTHER_RANDOM_SECRET
OMNIPBX_TURN_REALM=192.168.1.50
OMNIPBX_TURN_EXTERNAL_IP=192.168.1.50
~~~

Generate secrets with:

~~~bash
openssl rand -hex 24
~~~

Start and inspect:

~~~bash
docker compose -f compose.yaml -f compose.dev.yaml up -d --build
docker compose -f compose.yaml -f compose.dev.yaml ps
docker compose -f compose.yaml -f compose.dev.yaml logs -f --tail=150 app
~~~

Open http://SERVER_IP:18000/setup. Stop without deleting data:

~~~bash
docker compose -f compose.yaml -f compose.dev.yaml stop
~~~

Compose down preserves named volumes unless --volumes is supplied. Never add
--volumes if the database or recordings must be kept.

## 12. Run regression tests

From the repository root:

~~~bash
python3 -m unittest discover -s tests -v
~~~

Tests cover rendering, authentication, permissions, security, extensions, call
classification/logs, live events, CRM APIs, softphone, status, date ranges,
auto-dialer, and model validation. They do not replace a real two-phone test.

# Part C: Build it from nothing

## 13. Construction sequence

Build thin vertical slices. Make each stage work before adding the next.

### Stage 0: Define boundaries

- PostgreSQL is the source of truth for users, routes, and settings.
- Python validates changes and renders Asterisk files.
- Asterisk receives active generated configuration and handles calls.
- Caddy owns web TLS and reverse proxying.
- coturn helps browser media cross NAT.

This avoids treating hand-edited Asterisk lines as the product database.

### Stage 1: Create the skeleton

~~~text
omnipbx/
├── VERSION
├── README.md
├── apps/app/
│   ├── Dockerfile
│   ├── entrypoint.sh
│   ├── requirements.txt
│   ├── asterisk-config/
│   └── app/
│       ├── main.py
│       ├── web.py
│       ├── api/
│       ├── core/
│       ├── features/
│       ├── models/
│       ├── services/
│       ├── static/
│       └── templates/
├── deploy/
│   ├── .env.example
│   ├── compose.yaml
│   ├── compose.dev.yaml
│   ├── caddy/bootstrap.sh
│   ├── postgres/init/001-bootstrap.sql
│   └── runtime/
├── docs/
├── scripts/
└── tests/
~~~

### Stage 2: Build four services

The full manifest is [deploy/compose.yaml](../deploy/compose.yaml). Its core:

~~~yaml
services:
  app:
    image: saroarsabbir/omnipbx:0.1.8
    env_file: [.env]
    depends_on:
      postgres:
        condition: service_healthy
  postgres:
    image: postgres:18
  caddy:
    image: caddy:2
    depends_on: [app]
  turn:
    image: coturn/coturn:4.6
~~~

Production Compose adds ports, environment, mounts, volumes, and coturn
arguments. [compose.dev.yaml](../deploy/compose.dev.yaml) builds locally and
mounts the Python package over the image.

### Stage 3: Put Python and Asterisk in the app image

[apps/app/Dockerfile](../apps/app/Dockerfile) has two stages:

1. Debian builds Asterisk 22.9.0 with bundled PJSIP, without DAHDI/PRI.
2. Runtime receives Asterisk, Opus, ODBC, Python, Docker CLI/Compose,
   application dependencies, source, and static Asterisk configuration.

Python dependencies:

~~~text
fastapi
uvicorn[standard]
psycopg[binary]
pydantic-settings
jinja2
python-multipart
fastapi-mail
~~~

[entrypoint.sh](../apps/app/entrypoint.sh) creates directories; writes ODBC and
AMI config; initializes schema; renders config; starts Asterisk; and starts
Uvicorn.

### Stage 4: Prove web plus database

Begin with environment settings:

~~~python
class Settings(BaseSettings):
    db_host: str = "postgres"
    db_port: int = 5432
    db_name: str = "omnipbx"
    db_user: str = "omnipbx"
    db_password: str = "change-me"
    model_config = SettingsConfigDict(env_prefix="OMNIPBX_")
~~~

Add GET /health, database connection dependency, schema initialization, and one
extensions table. Confirm an insert before telephony. See
[settings.py](../apps/app/app/core/settings.py),
[db.py](../apps/app/app/core/db.py), and
[main.py](../apps/app/app/main.py).

### Stage 5: Generate one SIP extension

~~~sql
CREATE TABLE extensions (
    id BIGSERIAL PRIMARY KEY,
    extension VARCHAR(32) NOT NULL UNIQUE,
    display_name VARCHAR(128) NOT NULL,
    secret VARCHAR(128) NOT NULL,
    context VARCHAR(64) NOT NULL DEFAULT 'omnipbx-internal',
    transport VARCHAR(40) NOT NULL DEFAULT 'transport-udp',
    codecs VARCHAR(200) NOT NULL DEFAULT 'ulaw,alaw,opus',
    enabled BOOLEAN NOT NULL DEFAULT TRUE
);
~~~

Generate an endpoint, auth, AOR, and dialplan entry per enabled extension:

~~~ini
; pjsip.conf
[transport-udp]
type = transport
protocol = udp
bind = 0.0.0.0:5060

#include generated/pjsip.generated.conf
#include generated/pjsip.trunks.generated.conf
~~~

~~~ini
; extensions.conf
[omnipbx-internal]
include => from-internal-trunks
include => from-internal-ring-groups
include => from-internal-queues
include => from-internal-ivrs

#include generated/extensions.generated.conf
#include generated/extensions.trunks.generated.conf
#include generated/ring_groups.generated.conf
#include generated/queues_dialplan.generated.conf
#include generated/ivrs.generated.conf
#include generated/inbound_routes.generated.conf
~~~

The full renderer is [asterisk.py](../apps/app/app/services/asterisk.py). Its
sync function reads enabled rows, writes runtime files, and runs
asterisk -rx "core reload".

### Stage 6: Add the admin application

Use one repeatable pattern:

~~~text
features/extensions/ui.py      HTML routes
features/extensions/api.py     JSON routes
models/extension.py            validation
services/extensions.py         SQL and business rules
templates/extensions/...       HTML
static/js/users.js              browser behavior
static/css/users.css            styling
~~~

main.py registers routes/middleware. web.py injects navigation, user,
permissions, update state, CSS, and JS. Build extensions end-to-end; repeat for
trunks, routes, groups, queues, and IVRs.

### Stage 7: Add setup and authentication

Create singleton settings, admin users, secrets, and a setup guard. With no
setup allow only /setup, /static, and /health. Then require signed sessions.
Passwords use salted PBKDF2-HMAC-SHA256. Middleware checks bans, read-only
behavior, and permissions before protected routes.

### Stage 8: Add HTTPS and browser calling

Generate Caddy from database settings:

~~~caddyfile
{
  http_port 80
  https_port 443
  default_sni pbx.example.com
  auto_https disable_redirects
}

pbx.example.com:443 {
  handle /ws* {
    reverse_proxy https://app:8089 {
      transport http {
        tls_insecure_skip_verify
      }
    }
  }
  reverse_proxy app:18000
}
~~~

The app writes deploy/runtime/caddy/Caddyfile through a shared mount. /ws goes
to Asterisk secure WebSocket; other traffic goes to FastAPI. coturn supplies
browser ICE relay.

### Stage 9: Add trunks and call flow

1. Trunk endpoint/auth/AOR/identify and optional registration.
2. Outbound patterns, digit changes, and permissions.
3. Inbound context and DID matching.
4. Extension, group, queue, IVR, and voicemail destinations.
5. Working-hours and welcome-message wrappers.
6. MixMonitor recording and metadata.

~~~text
form/API -> validation -> service SQL transaction
         -> sync_asterisk_config -> generated files -> Asterisk reload
~~~

### Stage 10: Store call history

The entrypoint writes PostgreSQL ODBC definitions. Asterisk writes cdr_raw call
summaries and cel_raw detailed events. Services classify direction, trunk,
route, queue, IVR, caller/callee, and recording, grouping legs by linkedid.

### Stage 11: Add live control and integrations

AMI stays at 127.0.0.1:5038 inside app/Asterisk. The live hub creates call/device
state, server-sent events, supervisor actions, and CRM events. Boundaries are:

- Session-protected UI/API
- X-API-Key protected /crm-api
- Scheduled API Push for logs/callbacks
- Real-time webhook and screen-pop streams

### Stage 12: Automate operations

Only after manual operation works should the installer automate Docker, ports,
firewall, secrets, systemd, image pulls, verification, CLI, and updates.

The product broadly evolved from container/PBX foundation, through releases and
setup/authentication, feature modules, AMI live overview, routing/system tools,
webphone and SIP/NAT reliability, reporting, auto-dialer, and CRM/API delivery.

# Part D: Architecture reference

## 14. System diagram

~~~mermaid
flowchart LR
    Admin[Admin or agent browser] -->|HTTP/HTTPS| Caddy
    Webphone[Browser webphone] -->|WSS /ws| Caddy
    Phone[SIP phone] -->|SIP UDP| Asterisk
    Provider[SIP provider] -->|SIP and RTP| Asterisk
    Caddy -->|UI and API| FastAPI
    Caddy -->|WebSocket 8089| Asterisk
    Webphone <-->|ICE/media relay| TURN[coturn]
    FastAPI <-->|SQL| Postgres[(PostgreSQL)]
    FastAPI -->|generated config and reload| Asterisk
    Asterisk -->|CDR/CEL over ODBC| Postgres
    Asterisk -->|AMI on loopback| FastAPI
    FastAPI -->|webhooks/API push| CRM[External CRM]
    Phone <-->|RTP audio| Asterisk
~~~

FastAPI and Asterisk share the app container, loopback, filesystem, and
lifecycle. That allows AMI to remain local-only.

## 15. Component ownership

| Component | Responsibility | Persistent data |
| --- | --- | --- |
| omnipbx-app | FastAPI, Asterisk, workers, rendering, updates | State, logs, recordings, sounds, MOH, runtime |
| omnipbx-postgres | Config, auth, CDR/CEL, security | PostgreSQL volume |
| omnipbx-caddy | HTTPS, certificates, proxy, /ws | Caddy volumes and runtime file |
| omnipbx-turn | STUN/TURN and media relay | Environment configuration |
| Host systemd | Starts/stops Compose at boot | systemd unit |

## 16. Startup sequence

~~~mermaid
sequenceDiagram
    participant H as systemd/Compose
    participant D as PostgreSQL
    participant E as app entrypoint
    participant A as Asterisk
    participant F as FastAPI
    participant C as Caddy
    H->>D: Start and wait for health
    H->>E: Start app
    E->>E: Create dirs, ODBC, AMI, TLS
    E->>D: Initialize schema
    E->>E: Render Asterisk files
    E->>A: Start Asterisk
    E->>F: Start Uvicorn
    F->>D: Idempotent schema update
    F->>A: Regenerate and reload
    F->>C: Write Caddyfile
    F->>F: Start push, live, dialer workers
    H->>C: Start Caddy watcher
~~~

Bootstrap SQL creates a foundation for a new database volume. core/db.py uses
idempotent CREATE/ALTER statements to update new and existing installations.

## 17. Repository map

| Path | Purpose |
| --- | --- |
| apps/app/app/main.py | Lifecycle, middleware, routers, mounts, health |
| apps/app/app/web.py | Jinja context, sidebar, topbar |
| apps/app/app/core | Settings, database, schema/migrations |
| apps/app/app/features | UI and JSON routes by feature |
| apps/app/app/models | Pydantic validation |
| apps/app/app/services | Rules, SQL, rendering, AMI, integrations |
| apps/app/app/templates | Jinja pages/components |
| apps/app/app/static | Browser JS/CSS |
| apps/app/asterisk-config | Static Asterisk roots/modules |
| deploy | Compose, environment, bootstrap, runtime |
| scripts | Install, update, maintenance, QA |
| tests | unittest regression suite |
| third_party/web-softphone-demo | Reference softphone assets |

## 18. Database ownership

| Group | Main tables |
| --- | --- |
| Telephony | extensions, trunks, inbound routes, ring groups/members, queues/members, IVRs/options |
| Call flow | working_hours, welcome_messages, call_routing_rules |
| Calls | cdr_raw, cel_raw, callback_followups |
| Access | admin_users, profiles, groups, permissions, secrets, reset tokens |
| Webphone | softphone_settings, softphone_extension_state |
| Integration | api_push settings/state/dead letters/delivery logs/tests |
| Campaigns | autodialer_campaigns, autodialer_leads |
| System/security | system/SMTP settings, audit, rules, failures, bans, custom/network settings |

Never hand-edit generated Asterisk files. Use UI/services or supported advanced
custom-configuration records.

## 19. Asterisk configuration

Static roots in apps/app/asterisk-config:

- modules.conf: minimal module list
- pjsip.conf: transports and generated PJSIP includes
- extensions.conf: base context and generated dialplan includes
- http.conf: HTTP 8088 and HTTPS 8089 for WebSocket
- rtp.conf: media range
- cdr_adaptive_odbc.conf and cel_odbc.conf: database destinations
- logger, voicemail, MOH, and queue roots

Generated files:

~~~text
/etc/asterisk/generated/pjsip.generated.conf
/etc/asterisk/generated/pjsip.trunks.generated.conf
/etc/asterisk/generated/extensions.generated.conf
/etc/asterisk/generated/extensions.trunks.generated.conf
/etc/asterisk/generated/inbound_routes.generated.conf
/etc/asterisk/generated/ring_groups.generated.conf
/etc/asterisk/generated/queues.generated.conf
/etc/asterisk/generated/queues_dialplan.generated.conf
/etc/asterisk/generated/ivrs.generated.conf
/etc/asterisk/generated/musiconhold.generated.conf
/etc/asterisk/generated/voicemail.generated.conf
~~~

pjsip.conf and rtp.conf are also rewritten from saved network settings.

## 20. Web permission flow

1. Caddy proxies HTTP/HTTPS.
2. Setup guard checks setup and administrator existence.
3. Security can block source IP/username.
4. Session identifies admin, read-only admin, or extension user.
5. CRM routes require X-API-Key.
6. Method/path maps to a feature permission.
7. Read-only principals cannot modify data except an allowed password path.
8. The route calls a service and returns HTML or JSON.

Update router registration, navigation, and services/permissions.py for a new
feature. Hiding a button is not authorization.

## 21. Important persistent paths

| Path/volume | Contents |
| --- | --- |
| /opt/omnipbx | Production checkout |
| /opt/omnipbx/deploy/.env | Secrets, versions, ports |
| /opt/omnipbx/deploy/runtime | Caddyfile, preflight, update state |
| omnipbx_postgres | Database |
| omnipbx_recordings | Recordings |
| omnipbx_sounds | Custom prompts |
| omnipbx_moh | Music on hold |
| omnipbx_asterisk_state | Registrar/state |
| omnipbx_logs | Asterisk logs |
| omnipbx_caddy_data | Certificates/internal CA |

# Part E: Operations and recovery

## 22. Environment reference

| Variable | Purpose |
| --- | --- |
| OMNIPBX_APP_IMAGE, OMNIPBX_APP_VERSION | App image/tag |
| POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD | Database identity/secret |
| OMNIPBX_WEB_PORT | Application port |
| OMNIPBX_PUBLIC_HTTP_PORT, OMNIPBX_PUBLIC_HTTPS_PORT | Caddy ports |
| ASTERISK_SIP_PORT | Host UDP mapped to Asterisk 5060 |
| ASTERISK_RTP_START, ASTERISK_RTP_END | Media range |
| OMNIPBX_TURN_PORT | TURN listener |
| OMNIPBX_TURN_MIN_PORT, OMNIPBX_TURN_MAX_PORT | TURN relay range |
| OMNIPBX_TURN_USERNAME, OMNIPBX_TURN_CREDENTIAL | Relay credentials |
| OMNIPBX_TURN_REALM, OMNIPBX_TURN_EXTERNAL_IP | Realm/public address |
| OMNIPBX_AMI_PASSWORD | Internal AMI secret |

After changing .env, recreate affected containers:

~~~bash
cd /opt/omnipbx/deploy
sudo docker compose -f compose.yaml up -d --force-recreate
~~~

## 23. Everyday commands

~~~bash
sudo omnipbx status
sudo omnipbx start
sudo omnipbx stop
sudo omnipbx restart
sudo omnipbx logs
sudo omnipbx logs postgres
sudo omnipbx unlock
sudo omnipbx check-update
sudo omnipbx update
~~~

The systemd production service starts all four:

~~~bash
sudo systemctl status omnipbx
sudo systemctl restart omnipbx
~~~

Explicit full-stack start:

~~~bash
cd /opt/omnipbx/deploy
sudo docker compose -f compose.yaml up -d postgres app caddy turn
~~~

The current omnipbx start helper names postgres, app, and caddy; use systemd or
the explicit command when coturn must also start.

## 24. Health and diagnostics

~~~bash
curl -fsS http://127.0.0.1:18000/health
sudo docker compose -f /opt/omnipbx/deploy/compose.yaml ps
sudo docker logs --tail=150 omnipbx-app
sudo docker logs --tail=150 omnipbx-postgres
sudo docker logs --tail=150 omnipbx-caddy
sudo docker logs --tail=150 omnipbx-turn
sudo docker exec omnipbx-app asterisk -rx 'core show uptime'
sudo docker exec omnipbx-app asterisk -rx 'pjsip show endpoints'
sudo docker exec omnipbx-app asterisk -rx 'pjsip show registrations'
~~~

The web **Status** page also provides state, usage, logs, network checks,
controlled Asterisk CLI, SSL, security, and advanced configuration.

## 25. Backup and restore

The built-in **Backup & Restore** JSON currently contains system settings,
administrator users, SMTP settings, and internal secrets. It is sensitive.

It is not a complete copy of call flows, CDR/CEL, recordings, sounds, or
volumes. Full disaster recovery must back up:

1. /opt/omnipbx, especially deploy/.env and deploy/runtime.
2. PostgreSQL.
3. Recordings, sounds, MOH, Asterisk state, and Caddy data volumes.

Database dump:

~~~bash
sudo docker exec omnipbx-postgres pg_dump -U omnipbx -d omnipbx -Fc > omnipbx-postgres.dump
~~~

Store backups encrypted/off-server and rehearse restore on a test system.

## 26. Updates

~~~bash
sudo omnipbx check-update
sudo omnipbx update
~~~

The updater checks git changes/divergence, fast-forwards, updates the image,
pulls/rebuilds, and restarts. Back up first. Local tracked edits stop automatic
update rather than being overwritten.

## 27. Security checklist

- Replace every placeholder database, TURN, AMI, SIP, API, and admin secret.
- Use public HTTPS or trusted private HTTPS.
- Restrict SIP to provider IP and trusted networks when possible.
- Never expose PostgreSQL, AMI 5038, Asterisk HTTP 8088, or Docker socket.
- Protect .env, private keys, backups, and recordings.
- Give users only required permissions.
- Configure/test SMTP recovery.
- Review audit logs, failures, bans, trunk use, and unexpected destinations.
- Block premium/international patterns unless required.
- Update after backup/testing.
- Follow local recording notice and consent law.

## 28. Troubleshooting

### Setup page does not open

~~~bash
sudo systemctl status omnipbx --no-pager -l
sudo docker compose -f /opt/omnipbx/deploy/compose.yaml ps
sudo docker logs --tail=200 omnipbx-app
curl -v http://127.0.0.1:18000/health
~~~

Use the selected port in deploy/.env. Check host/cloud/router firewalls.

### Phone cannot register

Check server, SIP port, extension, SIP secret, and transport:

~~~bash
sudo docker exec omnipbx-app asterisk -rx 'pjsip show endpoints'
sudo docker exec omnipbx-app asterisk -rx 'pjsip show contacts'
~~~

### Calls disconnect after about 32 seconds

Confirm /etc/docker/daemon.json is valid JSON containing:

~~~json
{
  "userland-proxy": false
}
~~~

Do not replace other Docker keys. Restarting Docker interrupts containers.

### One-way or no audio

Check RTP range in router, cloud firewall, host firewall, Compose, and OmniPBX.
Verify external address/local networks. SIP can work while RTP is blocked.

### Browser webphone fails

Confirm HTTPS is trusted, /ws reaches Caddy, extension uses WSS, softphone is
enabled, and TURN address/ports are reachable.

### Trunk does not register

Check host, credentials, DNS/network, and transport. Ask whether the provider
uses IP authentication instead of registration.

### Admin blocked or password lost

~~~bash
sudo omnipbx unlock
sudo omnipbxctl reset-admin-password YOUR_USERNAME --generate
~~~

Save the generated password securely and change it after login.

### Certificate fails

Confirm DNS, inbound 80/443, port conflicts, and domain:

~~~bash
sudo docker logs --tail=200 omnipbx-caddy
~~~

### Database errors after changing .env

Changing POSTGRES_PASSWORD in .env does not change the password in an existing
PostgreSQL volume. Restore the old value or plan a rotation in both places.

## 29. Developer change guide

| Change | Start with |
| --- | --- |
| Page | features/name/ui.py, template, JS, CSS |
| JSON API | features/name/api.py and model |
| SQL/business behavior | services/name.py |
| Table/column | core/db.py; bootstrap SQL for new installs |
| Dialplan/PJSIP output | services/asterisk.py and rendering tests |
| Static Asterisk config | asterisk-config files |
| Startup worker | main.py lifespan and worker lifecycle |
| Login/session/reset | services/auth.py and auth routes |
| Permission/navigation | services/permissions.py and web.py |
| TLS/access | services/setup.py and setup/settings routes |
| Ports/images/volumes | Compose, env example, installer |
| Install/update | scripts/install.sh and scripts/update.sh |

New feature order:

1. Model and validation.
2. Schema/migration.
3. Service and transaction.
4. Asterisk renderer if needed.
5. API/UI routes.
6. Template, JS, CSS.
7. Permission and navigation.
8. Unit and real call-flow tests.
9. Deployment/release documentation if affected.

## 30. Production-ready definition

The dashboard opening is not enough. Production is ready when:

- Containers remain healthy after reboot.
- HTTPS is trusted and admin access is restricted.
- Two internal phones have reliable two-way audio.
- Inbound/outbound calls and caller ID work.
- Queue/IVR/timeout/after-hours paths are tested.
- CDR/CEL, reports, recordings, and timezone are correct.
- Webphone works from required networks, including TURN fallback.
- SMTP and server-side password recovery are tested.
- Encrypted off-server backup and restore rehearsal exist.
- Monitoring, updates, provider limits, and emergency owners are known.

## 31. Related documents

- [README.md](../README.md): detailed developer feature/route map
- [Release workflow](release.md): images and updates
- [Laravel CRM integration](laravel-crm-integration.md): CRM examples
- [Legacy feature inventory](legacy-feature-inventory.md): earlier inventory
- [Phase 1](phase1.md): original smallest foundation
