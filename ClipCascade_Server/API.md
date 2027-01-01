# ClipCascade server API and alternative-client implementation guide

This reference describes the HTTP endpoints and WebSocket protocols implemented by
the ClipCascade server in this repository. Paths are relative to your server URL
(for example, `http://localhost:8080`). Use HTTPS/WSS when accessing a remote server.
There is no `/api` prefix.

This document describes the **checked-in implementation**, including the desktop
and mobile payload conventions required to communicate with existing clients.
Use `/server-version` to identify the running server; deployed builds may differ
from this tree. There is no separately versioned API or generated OpenAPI contract.
Optional transfer capabilities are advertised per connection, and P2S provides a
recipient-discovery endpoint. Probe capabilities instead of assuming support from
a version number. Legacy JSON transfers remain supported.

## Contents

- [Client implementation roadmap](#client-implementation-roadmap)
- [Authentication and CSRF](#authentication-and-csrf)
- [Accounts with a key of their own](#accounts-with-a-key-of-their-own)
- [Response conventions](#response-conventions)
- [Public HTTP endpoints](#public-http-endpoints)
- [Authenticated HTTP endpoints](#authenticated-http-endpoints)
- [Admin HTTP endpoints](#admin-http-endpoints)
- [Signing in a phone with a code](#signing-in-a-phone-with-a-code)
- [Signed-in devices](#signed-in-devices)
- [Clipboard WebSocket protocols](#clipboard-websocket-protocols)
- [Sending files between two devices](#sending-files-between-two-devices)
- [Files for a device that is off](#files-for-a-device-that-is-off)
- [Sharing with someone without an account](#sharing-with-someone-without-an-account)
- [Finding a server at home](#finding-a-server-at-home)
- [Clipboard payload encoding and encryption](#clipboard-payload-encoding-and-encryption)
- [Size limits and deployment configuration](#size-limits-and-deployment-configuration)
- [Recovery and troubleshooting](#recovery-and-troubleshooting)
- [Interoperability acceptance checklist](#interoperability-acceptance-checklist)
- [Implementation sources](#implementation-sources)

## Client implementation roadmap

1. Collect the server base URL, exact username, and original password. To work
   with official clients, also collect matching encryption settings: enabled
   (default `true`), PBKDF2 iterations (default `664937`), and extra salt (default
   empty string). The server does not supply these encryption settings.
2. Obtain a pre-login CSRF token and cookie, submit the password digest, retain
   the post-login cookies, and confirm identity with `/whoami`.
3. Fetch `/csrf-token`, `/server-mode`, `/server-version`, and `/max-size`.
   In P2P mode, also fetch `/stun-url`.
4. Establish the selected authenticated WebSocket transport. P2S uses STOMP;
   P2P uses JSON signaling followed by WebRTC data channels.
5. Start with the legacy JSON format, or negotiate the optional CCB1 binary format
   described below. Encode and optionally encrypt the complete content before
   wrapping it in its transport envelope. Fragment only for P2P data channels.
6. Receive, reassemble where needed, decrypt, decode, and apply the clipboard
   update. Suppress local clipboard events caused by received updates and suppress
   your own P2S echo.
7. Handle disconnects, expired sessions, peer changes, and explicit logout.
   Reconnect transports and subscriptions; there is no offline replay.

| Property | P2S | P2P |
| --- | --- | --- |
| Default server mode | Yes | Opt-in |
| Socket endpoint | `/clipsocket` | `/p2psignaling` |
| Socket application protocol | STOMP | JSON signaling |
| Clipboard transport | Server relays STOMP messages | WebRTC `cliptext` data channels |
| Recipient selection | Same-user sessions; optional recipient selection and receive-size filtering | Client selects connected peers of that username, respecting advertised receive limits |
| Sender receives own update | Legacy JSON defaults to yes; opt-out supported; binary never echoes | Client does not create a connection to itself |
| Server sees clipboard envelope | Yes; payload may be encrypted | No; sees signaling |
| Clipboard persistence / history / replay | None | None |

A device is a connection, not a registered resource. There are no device tokens,
HTTP clipboard upload/download routes, room-management routes, delivery-status
routes, or password-reset/email-verification flows in this API. The `email` and
`otp` admin record fields do not imply such flows exist.

## Authentication and CSRF

The server uses Spring Security form login and session cookies. It does not
provide API keys, bearer tokens, or HTTP Basic authentication. Preserve cookies
across requests, including the session cookie returned after login; the cookie
name is normally `JSESSIONID`. The optional JDBC session store explicitly uses
`JSESSIONID` too. Treat the cookie value as opaque and honor its path/domain and
Secure attributes; never decode or invent it.

1. `GET /login` and retain the cookies. Read the hidden `_csrf` input from the HTML.
2. `POST /login` with form fields `username`, `password`, and `_csrf`, using the
   same cookies. The password must be the **lowercase hexadecimal SHA3-512 digest
   of the UTF-8 password**, matching the official clients. Do not use Keccak-512.
   For an [account with a key of its own](#accounts-with-a-key-of-their-own) the form is another one.
3. Successful login redirects to `/`; failed login redirects to `/login?error`.
   A redirect or an HTML response alone does not prove authentication succeeded.
4. Verify the session with `GET /whoami`. Fetch `GET /csrf-token` after login to
   obtain the current token for subsequent mutations.

A reused anonymous session need not return a fresh `Set-Cookie` on `GET /login`.
Use a cookie jar throughout; do not copy a complete `Set-Cookie` value (including
its attributes) into a request's `Cookie` header. `/validate-session` returning
exactly `OK` is also an authentication check. A failed form login can return
HTTP 200 after following its redirect, so the final HTTP status alone is insufficient.

For deployments, see the [reverse-proxy setups and connection checker](reverse-proxy/README.md).
Preserve the public HTTPS origin and port in forwarding headers. Native clients
must reach the whole application without an external interactive SSO challenge,
including authenticated metadata routes and the `/` login-success redirect.

`POST`, `PUT`, and `DELETE` requests require a CSRF token, including login,
signup, and logout. The only exceptions are the two requests of a phone that
[signs in with a code](#signing-in-a-phone-with-a-code). For authenticated JSON requests, send the token in the header
named by `headerName` in `/csrf-token` (normally `X-CSRF-TOKEN`). Form requests can
send it using `parameterName` (normally `_csrf`). Fetch a new token after signing
in again. `/csrf-token` itself requires authentication; use the login/signup HTML
to obtain an initial token.

Example using Python with the `requests` package installed:

```python
import getpass
import hashlib
from html.parser import HTMLParser

import requests


class CsrfParser(HTMLParser):
    token = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("name") == "_csrf":
            self.token = attrs.get("value")


base = "http://localhost:8080"
session = requests.Session()
login_page = session.get(base + "/login", timeout=15)
login_page.raise_for_status()
parser = CsrfParser()
parser.feed(login_page.text)
if not parser.token:
    raise RuntimeError("Login page did not provide a CSRF token")

username = input("Username: ")
raw_password = getpass.getpass("Password: ")
password = hashlib.sha3_512(raw_password.encode("utf-8")).hexdigest()
response = session.post(
    base + "/login",
    data={"username": username, "password": password, "_csrf": parser.token},
    allow_redirects=False,
    timeout=15,
)
from urllib.parse import urlsplit

if response.status_code != 302 or urlsplit(response.headers.get("Location", "")).path != "/":
    raise RuntimeError("Login failed: " + str(response.status_code))

identity = session.get(base + "/whoami", allow_redirects=False, timeout=15)
identity.raise_for_status()
print(identity.json())  # {"username": "...", "role": "USER"} or role "ADMIN"

response = session.get(base + "/csrf-token", timeout=15)
response.raise_for_status()
csrf = response.json()
session.headers[csrf["headerName"]] = csrf["token"]

# Reuse session for authenticated requests, including JSON mutations:
# session.put(base + "/update-password", json={"newPassword": new_digest}, timeout=15)
```

Password fields in signup, registration, and password updates use the same
SHA3-512 digest convention. The server applies BCrypt to the submitted value for
storage. Usernames must be nonblank and cannot start or end with spaces. Roles
are uppercase `USER` and `ADMIN`; admin registration permits only `USER`.

### Credential and session lifecycle

The digest is 128 lowercase hexadecimal characters. SHA3-512 and the clipboard
PBKDF2 key are separate derivations: **keep the original password for encryption**.
The server BCrypt-hashes the submitted credential; its validator only checks
that a password is nonempty, not that it has the correct digest shape. Submitting
plaintext during registration can therefore create an account incompatible with
the official login convention. The login digest is itself a reusable credential;
protect it and the session cookie as you would a password.

Usernames are used as supplied for login and key derivation; do not silently
lowercase or normalize them. Registration checks existing names case-insensitively,
while authentication looks up the supplied ID. Use the exact stored spelling.
There is no application-level maximum-length contract beyond database/framework
constraints. Username and password changes require deriving a new clipboard key
on every client because both inputs participate in key derivation.

- Multiple concurrent login sessions are allowed (no configured maximum).
- `POST /logout` ends the current HTTP session and closes its STOMP, P2P
  signaling, and file sharing WebSockets. Other logins stay connected. Clients should still
  clean up their local connections, including direct WebRTC peer connections.
- `DELETE /logout-session` revokes every session for the current username, not
  merely the calling device. `DELETE /my-devices/{id}` revokes a single one, see
  [Signed-in devices](#signed-in-devices). Admin per-user/global logout does the analogous
  operation. Account password/status/name changes and deletion also revoke the
  affected user's sessions and close tracked local sockets with code `1008`,
  reason `Session revoked`.
- Revoking signaling does not itself terminate an already-established direct
  WebRTC channel. A client must close its data channels and peer connections when
  its session is revoked or it logs out.
- Default HTTP inactivity timeout is `525960m`, configurable by the operator.
  Do not assume a live socket refreshes HTTP session activity. Check
  `/validate-session` when resuming or troubleshooting a connection.
- Sessions are stored in the database (default), so unexpired ones survive a server
  restart; sockets always need reconnecting. With session persistence disabled, a
  restart loses them. Disabling persistence clears its stored sessions.
- A stored session that never signs in lasts one day. `/health`, `/ping`, `/link` and
  `/assets/**` neither use nor create a session. The phone's requests under
  `/device-links` create one only when they end in a sign-in.

### Where a request comes from

Wrong passwords and everything on `/sharing` are counted by address. A name may be tried
wrongly `CC_MAX_ATTEMPTS_PER_IP` times from one address and from
`CC_MAX_UNIQUE_IP_ATTEMPTS` addresses. All IPv6 addresses of one `/64` count as one,
written like `2001:db8:1:2::/64`. Anybody can write anything into a header, so the
address of the connection counts, with one exception: `X-Forwarded-For` from a proxy.

- By default **one** proxy: on this computer always, and at a private address (another
  container, for example) when `SERVER_FORWARD_HEADERS_STRATEGY` is `framework` or
  `native`. Only the last address in the header counts, which this proxy added itself.
- With `CC_TRUSTED_PROXIES` exactly those in the list: addresses, ranges like
  `104.16.0.0/13`, `private` for this computer and all private networks, or `none`. The
  header is then read from its end up to the first address that is not in the list. This
  is for several proxies in a row, or one at a public address, such as a CDN.

`Forwarded`, `X-Real-IP` and all other headers never count here. When a header is ignored
although it looks like a proxy's, the log says once what to set. The same address is shown to
the administrator as the last sign-in and at sign-up, IPv6 there in full.

### Signup sequence

Fetch `/signup` for the CSRF token, then `/captcha` using the same cookie jar.
Display the PNG to the user and submit the answer with the username, password
**digest**, and CSRF token as URL-encoded form data. The captcha is 200 × 50 pixels
with 5–6 alphanumeric characters, compared case-insensitively. Fetching another
captcha replaces the previous answer. Validation consumes the answer even on a
failed attempt, so fetch a fresh captcha before retrying signup. Registration
success is plain text and does not create an authenticated session: log in next.
Duplicate usernames, invalid fields, and the operator's account-count limit can
all cause registration failure. There is no public signup-enabled JSON endpoint.

### Browser clients and origins

A same-origin browser client can use its cookie jar automatically for WebSockets
and same-origin `fetch`. JavaScript cannot set a `Cookie` header on a browser
WebSocket. Native clients must copy the applicable authenticated cookies into the
HTTP upgrade request. Do not put credentials in a WebSocket URL or STOMP body.

`CC_ALLOWED_ORIGINS` controls WebSocket origin checks; it does not enable
cross-origin HTTP CORS. This source has no general HTTP CORS configuration. A
separately hosted browser client therefore needs deployment support for its HTTP
requests and cookies, or a same-origin reverse proxy. Persistent-session cookies
use HttpOnly and SameSite=Lax; Secure follows whether the request is secure.
Configure TLS/proxy forwarding consistently and retain certificate verification.
Routes below are application-root paths; a proxy path prefix requires appropriate
rewrites, including redirects (login success explicitly redirects to `/`).

## Accounts with a key of their own

An account is of one of two kinds. In the older one the password itself makes the clipboard key, as described in
[Encryption derivation](#encryption-derivation-and-legacy-wire-representation). In the newer one, `v` 2, the key is
random and the server keeps it in a box that only the password opens; the server gets a proof instead of the digest.
An account changes only when its owner asks an app to. [KEYS.md](../docs/v1/KEYS.md) is the definition: section 3 has
the keys and passwords, section 4 every request and answer, section 5 the packets, and
[keys_vectors.json](../docs/v1/keys_vectors.json) the examples to test with. In short:

| Method | Path | Input / response |
| --- | --- | --- |
| GET | `/sign-in-parameters?username=alice` | Public, makes no session. `{"v":1}`: send the digest. `{"v":2,"salt":"…","rounds":1000000}`: send `v2.` and the proof. Names that do not exist get an answer too, always the same. 60 a minute for each address, then `429`. Older servers redirect to `/login`. |
| GET | `/sign-in-parameters/new-account` | Public. How a new account starts here: `{"v":1}` or `{"v":2,"rounds":1000000}`. |
| GET | `/account-protection` | For a session: `{"v":1,"keyId":null}` or `{"v":2,"keyId":"…"}`. |
| POST | `/account-key/open` | `{"proof":"v2.…"}`; the box, `{"keyId":"…","wrapped":"…"}`. |
| POST | `/account-key` | `{"proof","replaces","keyId","wrapped"}`; puts a key in place of the one named in `replaces`. |
| POST | `/account-key/move` | `{"currentPassword","salt","rounds","proof","keyId","wrapped"}`; makes an older account a newer one and ends its other sessions. |

They refuse with a status of 4xx and `{"reason":"…"}`. After five wrong proofs of one login within 15 minutes they answer
`429` with `{"reason":"wait","minutes":n}`. For an account of the newer kind the server passes on only packets with
`"sealed":2`, and nothing on `/app/cliptext`.

`CC_NEW_ACCOUNTS_WITH_OWN_KEY=true` (default `false`) makes accounts of the newer kind on the web pages. Leave it off
until everybody's apps are at version 3.13.0 or later: older ones say that the password is wrong.

`java -jar ClipCascade-Server-JRE_21.jar reset-admin-password` gives the administrator a new password, and
`end-all-logins` signs every device out. Both work on the stopped server's database, in its folder and with its
settings, and open no port.

## Response conventions

Successful data requests return JSON objects/arrays or plain text, as listed
below. Successful mutations generally return `200` with a plain-text message,
such as `Password updated successfully`; there is no common JSON response wrapper.

Validation failures and exceptions handled by `ResponseEntityUtil` return `400`
with plain-text error messages. Most admin role checks also return `400 Forbidden`.
The two admin session logout endpoints explicitly return `403 Forbidden` for a
non-admin. Missing/invalid CSRF tokens produce `403` through Spring Security.
Unauthenticated requests generally redirect to `/login`; expired sessions can
redirect to `/login?expired`. Clients should inspect redirects and content types
before parsing JSON. Malformed request bodies or unhandled exceptions may produce
Spring's error responses rather than these plain-text messages.

## Public HTTP endpoints

These routes do not require authentication. Public mutations still require CSRF,
except `claim` and `finish`, which require a header that web pages cannot send.

| Method | Path | Input / response |
| --- | --- | --- |
| GET | `/health` | Plain text `OK`. |
| GET | `/ping` | Plain text `pong`. |
| GET | `/login` | Login HTML with a CSRF form token. |
| POST | `/login` | Form fields `username`, `password`, `_csrf`; redirects as described above. |
| GET | `/signup` | Signup HTML if enabled; otherwise redirects to `/`. |
| POST | `/signup` | Form fields `username`, `password`, `captchaInput`, `_csrf`. Returns `User registered successfully` or `400` (for example, `Captcha validation failed` or `Signup is disabled`). Does not log the user in. |
| GET | `/captcha` | PNG captcha when signup is enabled; keep its session cookies for signup. Returns an empty body when signup is disabled. |
| GET | `/logout` | Logout confirmation HTML; does not itself perform logout. |
| POST | `/logout` | CSRF-protected session logout; redirects to `/login?logout`. |
| GET | `/link` | HTML page that a scanned code opens. It hands the part of its address after `#` to the app; the server never receives that part. |
| POST | `/device-links/{id}/claim`, `/device-links/{id}/finish`, `/device-links/{id}/leave` | For a phone without a session. See [Signing in a phone with a code](#signing-in-a-phone-with-a-code). |
| GET | `/share` | HTML page on which two devices pair with a code. The part of its address after `#` holds a secret that the server never receives. Without `CC_SHARE_ENABLED` it says that Share is switched off and how to switch it on. |
| GET | `/share-info` | `{"version":1,"enabled":true,"stunUrl":"stun:…"}`; `{"version":1,"enabled":false,"stunUrl":""}` when it is switched off. With `refuses` and `minutes` when this address cannot connect. Older servers redirect to `/login`. See [Sharing with someone without an account](#sharing-with-someone-without-an-account). |
| GET | `/get`, `/give` | HTML pages on which somebody without an account downloads files with a link, or sends some. The part of their address after `#` holds keys that the server never receives. Without `CC_LINKS_ENABLED` they say that this server does not offer it. |
| GET, POST, PUT, DELETE | `/open/links/**`, `/open/inboxes/**` | What these two pages ask. See [Links for people without an account](#links-for-people-without-an-account). |
| GET | `/server-identity?n={nonce}` | Proof of which server this is, for apps in the same home network: `{"id":"…","publicKey":"…","signature":"…"}`. Needs the header `X-ClipCascade-Find: 1`. `404` unless `CC_DISCOVERY_ENABLED=true` and the request comes straight from a home address to the address in its `Host`. See [Finding a server at home](#finding-a-server-at-home). |
| GET | `/help` | Redirects to the configured project help URL. |
| GET | `/donate` | Redirects to the donation URL when enabled, otherwise `/`. |

Static assets under `/assets/**` are public. `GET /` serves the authenticated
home UI (static `index.html`); it requires a session.

## Authenticated HTTP endpoints

All routes here require a logged-in user, including the configuration endpoints.

| Method | Path | Input / response |
| --- | --- | --- |
| GET | `/whoami` | `{"username":"alice","role":"USER"}`. |
| GET | `/validate-session` | Plain text `OK`. |
| GET | `/connected-devices` | `{"count":2}`: open sync connections of the authenticated username, without those opened with the caller's own session and without `/filesharing`; `Cache-Control: no-store`. |
| GET | `/csrf-token` | JSON containing `token`, `headerName`, and `parameterName`. |
| GET | `/server-mode` | `{"mode":"P2P"}` or `{"mode":"P2S"}`. |
| GET | `/stun-url` | `{"url":"..."}`; empty string in P2S mode. |
| GET | `/max-size` | `{"maxsize":1048576}`; configured message size in bytes (example value). |
| GET | `/max-message-size` | `{"maxmessagesize":1.0}`; configured message size in MiB (example value). |
| GET | `/donation-status` | `{"enabled":true}` or `{"enabled":false}`. |
| GET | `/server-version` | `{"version":"..."}` for the running server. |
| GET | `/file-sharing` | `{"version":1,"relayLimitBytes":104857600,"held":{"accountBytes":2147483648,"linkBytes":1610612736,"inboxBytes":1610612736,"hours":24,"links":false}}` in both modes. `relayLimitBytes` is `0` when the server passes on no files and `-1` when there is no limit. Older servers answer `404`. See [Sending files between two devices](#sending-files-between-two-devices). `held` is about [files for a device that is off](#files-for-a-device-that-is-off): `accountBytes` is `0` when this server keeps none, and older servers leave `held` out. `links` is `true` when [links](#links-for-people-without-an-account) can be made. `linkBytes` is the largest `heldBytes` of a link to download, `inboxBytes` the largest `mostBytes` of a link to send with. |
| GET, POST | `/held` | What waits for the calling device and what it has sent; announces a parcel. See [Files for a device that is off](#files-for-a-device-that-is-off) for this and the routes below it. |
| PUT, GET | `/held/{id}/records/{n}` | Adds records to a parcel; reads them. |
| POST | `/held/{id}/ready`, `/held/{id}/taken` | All records are there; what the receiver made of them. |
| DELETE | `/held/{id}` | Takes back what the calling device has sent, or a link of the account. |
| POST | `/inboxes` | JSON `{"id":"…","seconds":86400,"mostBytes":104857600}`; `201`. Makes a link with which others can send files to the calling device. See [Links for people without an account](#links-for-people-without-an-account). |
| DELETE | `/inboxes/{id}` | Ends it, with everything that waits in it. |
| GET | `/device-links` | `{"version":1,"contents":[1,2]}`: the kinds of box this server knows, only `1` when `contents` is missing. Older servers answer `404`. See [Signing in a phone with a code](#signing-in-a-phone-with-a-code) for this and the routes below it. |
| POST | `/device-links` | JSON `{"verifier":"…","box":"…"}`; `201` with the id of a new link. |
| GET, DELETE | `/device-links/{id}` | State of a link of the calling session; ends it. |
| POST | `/device-links/{id}/approve` | JSON `{"number":"0421"}`; lets the phone in. |
| GET | `/my-devices` | The devices that are signed in to the caller's account. Older servers answer `404`. See [Signed-in devices](#signed-in-devices). |
| DELETE | `/my-devices`, `/my-devices/{id}` | Signs out all devices but the calling one, or this one. |
| GET | `/clipbinary/recipients` | P2S only. `{"format":"ccb1","recipients":[{"id":"<STOMP session ID>","binary":true}]}` for the authenticated username; `Cache-Control: no-store`. See [P2S capabilities](#p2s-transfer-capabilities-and-recipient-discovery). |
| GET | `/latest-server-version` | `{"enabled":true,"current":"3.12.0","result":"new","newer":true,"server":"3.13.0","notes":{"vi":"…","en":"…"}}`; `Cache-Control: no-store`. Whether a newer version of this server is out. `result` is `new`, `latest`, `failed` or, while another request asks, `checking`; `server` (the newest version) and `notes` are missing until an answer could be read, and stay when a later question fails. This server asks its project's `version.json` only when somebody looks, at most once a day and once an hour after a failure. With `CC_UPDATE_CHECK_ENABLED=false`: `{"enabled":false,"current":"…"}`. |
| PUT | `/update-password` | JSON `{"currentPassword":"<SHA3-512 digest>","newPassword":"<SHA3-512 digest>"}`; for a [key of its own](#accounts-with-a-key-of-their-own) `{"currentPassword":"v2.…","salt":"…","rounds":1000000,"newPassword":"v2.…"}`. Updates the current user's password and expires their sessions. Five wrong current passwords of one login within 15 minutes: `429`. |
| DELETE | `/logout-session` | No body. Logs the current user out of all active sessions; returns a plain-text status. |

## Admin HTTP endpoints

All `/admin/*` routes below require an authenticated `ADMIN`. Mutations use
`Content-Type: application/json` when a JSON body is listed, plus a CSRF header.

| Method | Path | Input / response |
| --- | --- | --- |
| GET | `/admin/advance` | Redirects admins to `/#advanced`; a non-admin is redirected to `/`. |
| GET | `/admin/advance/fragment` | Admin-only HTML fragment containing Advanced dashboard tools and server configuration. Non-admins receive `403`. |
| GET | `/admin/default-password-status` | JSON booleans `usingDefaultPassword` and `showPrompt`. Reading the status consumes the prompt for the current login when the default password is active. Non-admins receive `403`. |
| GET | `/admin/server-version` | Same response as `/server-version`. |
| GET, POST | `/admin/latest-server-version` | Same response as `/latest-server-version`. POST, without a body, asks now, at most once a minute. |
| GET | `/admin/server-time` | Plain text `Epoch time: <seconds>`. |
| GET | `/admin/websocket-stats` | Plain-text statistics for the active WebSocket mode. |
| GET | `/admin/relay-usage` | `{"month":"2026-12","usedBytes":N,"limitBytes":N}`: what `/filesharing` and `/sharing` have passed on this month (UTC), counted as received and as sent. `limitBytes` 0 means no limit. |
| GET | `/admin/online-users` | JSON map of usernames to live connection counts, e.g. `{"alice":2}`. |
| GET | `/admin/all-users` | JSON array of user records, including the admin. |
| GET | `/admin/users` | JSON array of `USER` records. |
| GET | `/admin/user-details` | JSON array of `UserInfo` records. |
| GET | `/admin/bfa-snapshot` | JSON brute-force tracker map keyed by username; each value contains `ipAccessDetails`, `uniqueIpSet`, and `lockTimeout`. |
| GET | `/admin/bfa-snapshot-file` | Serialized tracker JSON as a byte response. A non-admin receives an empty body. |
| GET | `/admin/users/page` | Paginated user records; parameters below. |
| GET | `/admin/user-details/page` | Paginated user details, with an additional `enabled` field. |
| GET | `/admin/online-users/page` | Paginated records with `username` and `connections`. |
| GET | `/admin/bfa-snapshot/page` | Paginated tracker rows, one per username/source IP. |
| POST | `/admin/register-user` | JSON `{"username":"alice","password":"<SHA3-512 digest>","role":"USER","enabled":true}`. `enabled` defaults to `true` if omitted. With `salt` and `rounds`, and `v2.…` as `password`, an [account with a key of its own](#accounts-with-a-key-of-their-own), where that is switched on. |
| PUT | `/admin/toggle-user-status` | JSON `{"username":"alice","enabled":"false"}` (string value). Expires the target user's sessions. |
| PUT | `/admin/update-user-password` | JSON `{"username":"alice","newPassword":"<SHA3-512 digest>"}`, or with `salt`, `rounds` and `v2.…` for an [account with a key of its own](#accounts-with-a-key-of-their-own). Expires the target user's sessions. |
| PUT | `/admin/update-username` | JSON `{"oldUsername":"alice","newUsername":"alice2"}`. Expires sessions for the old username. |
| PUT | `/admin/unlock-user` | JSON `{"username":"alice"}`. Clears user and per-IP lockout timers while retaining the tracker entry. |
| DELETE | `/admin/delete-user` | JSON `{"username":"alice"}`. Expires sessions; the admin cannot be deleted. |
| DELETE | `/admin/logout-user-session` | JSON `{"username":"alice"}`. Logs out all sessions for that user. |
| DELETE | `/admin/logout-all-sessions` | No body. Logs out every user's sessions, including the admin's. |

User records contain `username`, `password` (returned as `null`), `role`, and
`enabled`. `UserInfo` fields are `username`, `markedForDeletion`, `firstSignup`,
`lastLogin`, `firstSignupIp`, `lastLoginIp`, `failedLoginAttempts`, `lockoutTime`,
`passwordChangedAt`, `email`, `otp`, `phone`, `firstName`, `lastName`, and `notes`.
Fields may be null. Paginated brute-force rows contain `username`, `sourceIp`,
`attempts`, `lockCount`, `lockTimeout`, `uniqueIpCount`, and `userLockTimeout`.

### Admin record schemas and operation results

`/admin/users` and `/admin/users/page` include only `USER` accounts;
`/admin/all-users` also includes the admin. User-info listings can contain records
marked for deletion whose user account no longer exists. There is one admin
account enforced at server startup; registration cannot create a second admin.

Example user record (the `password` field is deliberately cleared in listings):

```json
{"username":"alice","password":null,"role":"USER","enabled":true}
```

| User-info field | JSON type / interpretation |
| --- | --- |
| `username` | String account identifier |
| `markedForDeletion` | Boolean; retained record scheduled for startup purge |
| `firstSignup`, `lastLogin`, `passwordChangedAt` | Integer Unix epoch **seconds**, or null |
| `firstSignupIp`, `lastLoginIp` | String, or null |
| `failedLoginAttempts` | Integer login-history value; not the live brute-force tracker |
| `lockoutTime` | Human-readable duration string, or null; not an expiry timestamp |
| `email`, `otp`, `phone`, `firstName`, `lastName`, `notes` | String, or null; no public edit endpoints for these fields |
| `enabled` | Only in paginated user-details: boolean or null if no matching account |

Paginated user-details are **flat** objects, not `{info: {...}, enabled: ...}`.
The live brute-force snapshot is a map; its nested shape is:

```json
{
  "alice":{
    "ipAccessDetails":{
      "192.0.2.10":{"attempts":2,"lockCount":0,"lockTimeout":0}
    },
    "uniqueIpSet":["192.0.2.10"],
    "lockTimeout":0
  }
}
```

Here both `lockTimeout` fields are integer Unix epoch **seconds**; zero is the
reset epoch, not an indefinite lock. The outer timeout is user-wide; the nested
one is per source IP. `uniqueIpSet` serializes as an unordered array.
The paginated form flattens each username/IP into a row:

```json
{"username":"alice","sourceIp":"192.0.2.10","attempts":2,"lockCount":0,"lockTimeout":0,"uniqueIpCount":1,"userLockTimeout":0}
```

`/admin/bfa-snapshot-file` contains serialized JSON bytes of the tracker; it does
not promise a download filename or a JSON content type. `/admin/websocket-stats`
is human-readable, mode-dependent text, not a stable machine-readable schema.
Online-user counts describe live transport connections, not registered devices
or open P2P data channels. In P2P, a user with two signaling connections can still
have zero successfully negotiated data channels.

Successful mutations return `200` with the following plain-text bodies:

| Route | Success body |
| --- | --- |
| `/signup`, `/admin/register-user` | `User registered successfully` |
| `/update-password`, `/admin/update-user-password` | `Password updated successfully` |
| `/admin/update-username` | `Username updated successfully` |
| `/admin/toggle-user-status` | `User enabled successfully` or `User disabled successfully` |
| `/admin/delete-user` | `User deleted successfully` |
| `/admin/unlock-user` | `User unlocked successfully` |
| `/admin/logout-all-sessions` | `All users have been logged out of all active sessions.` |
| `/logout-session`, `/admin/logout-user-session` | `User 'alice' has been logged out of all active sessions.` or `No active sessions found for username: alice` |

These endpoints do not return the changed user record. Fetch the appropriate
listing after a change if the calling session remains valid. Representative
application failures are `400` with `Invalid user or password`, `Invalid user or
username`, `Invalid user or operation failed`, `User already exists or invalid
user`, `Role must be user`, `admin user cannot be deleted`, `Invalid username`,
or `User not found`. Exact error selection depends on the operation and validation
path; do not use string matching as a substitute for status handling.

The status-update endpoint parses its string `enabled` with
`Boolean.parseBoolean`: only case-insensitive `"true"` enables; other/missing values
become false. Always send an explicit `"true"` or `"false"`. Registration's `enabled`
is a JSON boolean instead. Password updates do not require an `oldPassword` field.
Rename can also rename the admin and invalidates its sessions if it is the target.
Deleting or renaming marks old user-info records for deletion, which can prevent
immediate reuse of the old name until startup cleanup. There is no user-facing
self-delete route.

Example authenticated mutation, using the `session` initialized above:

```python
# Administrative example; execute only when you intend to create this account.
# new_digest = hashlib.sha3_512(new_password.encode("utf-8")).hexdigest()
# result = session.post(base + "/admin/register-user", json={
#     "username": "alice", "password": new_digest,
#     "role": "USER", "enabled": True,
# }, allow_redirects=False, timeout=15)
# print(result.status_code, result.text)
```

### Pagination, sorting, and search

The four `/page` endpoints accept `page` (zero-based, default `0`), `size` (default
`10`), `sort`, `direction`, and `search`. Search trims whitespace and matches
case-insensitive substrings. `direction=desc` is case-insensitive; any other
nonempty direction is ascending. Unknown sort keys leave rows unsorted.

| Endpoint | Default sort / direction | Supported sort keys | Search fields |
| --- | --- | --- | --- |
| `/admin/users/page` | `username` / `asc` | `username`, `enabled` | Username |
| `/admin/user-details/page` | `lastLogin` / `desc` | All `UserInfo` fields above, plus `enabled` | Username, email, first/last name, phone, signup/login IP, notes |
| `/admin/online-users/page` | `connections` / `desc` | `username`, `connections` | Username |
| `/admin/bfa-snapshot/page` | `username` / `asc` | All brute-force row fields above | Username, source IP |

`size <= 0` returns all matching rows on page `0`. Page numbers outside the valid
range are clamped. Even an empty result reports at least one page. Response example:

```json
{
  "content": [{"username":"alice","connections":2}],
  "totalElements": 1,
  "totalPages": 1,
  "page": 0,
  "size": 10,
  "sort": "connections",
  "direction": "desc",
  "search": null
}
```

## Signing in a phone with a code

A computer that is signed in shows a QR code, the phone scans it, both show the
same four digits, and someone presses yes on the computer. The phone then has its
own session. [LINK.md](../docs/v1/LINK.md) describes the code, the encrypted box
and both apps; this section covers the HTTP part. The server stores a link in memory
only and never sees the secret in the code, so it cannot open the box.

Bodies are JSON of at most 8 KiB. Binary values are base64url without padding:
`verifier`, `claimKey` and `ticket` are 32 bytes (43 characters), and `verifier` is
the SHA-256 of `claimKey`. Refusals have an empty body.

The computer uses its session cookie and CSRF header as for every other request:

| Method | Path | Input / response |
| --- | --- | --- |
| POST | `/device-links` | `{"verifier":"…","box":"…"}`; `201 {"id":"<22 characters>","expiresInSeconds":120}`. Replaces the previous link of the same session. `429` when the user has 10 links or the server 1,000. |
| GET | `/device-links/{id}` | `{"state":"waiting"}`, then `{"state":"claimed","name":"RMX3301","kind":"android","number":"0421"}`, `approved` and `done` with the same fields. `{"state":"gone"}` for links that ended, never existed or belong to another session, even one of the same user; with `"reason":"left"` for 30 seconds when the phone cancelled. `done` can be read for 30 seconds. |
| POST | `/device-links/{id}/approve` | `{"number":"0421"}`; `204`, or `409` when no phone with this number is waiting. Repeating it is harmless. |
| DELETE | `/device-links/{id}` | Always `204`. Refuses the phone and ends the link. |

The phone has no session. It must send `X-ClipCascade-Link: 1` and
`Content-Type: application/json`:

| Method | Path | Input / response |
| --- | --- | --- |
| POST | `/device-links/{id}/claim` | `{"claimKey":"…","ticket":"…","name":"RMX3301","kind":"android"}`; `200 {"number":"0421","expiresInSeconds":60}`. The same ticket again gets the same answer. `kind` is one of `windows`, `mac`, `linux`, `android`. `409`: another phone has it. `403`: wrong `claimKey`; the fifth one ends the link. `410`: ended or unknown. |
| POST | `/device-links/{id}/finish` | `{"ticket":"…"}`; `202 {"state":"waiting"}` until someone said yes, then once `200 {"username":"lan","box":"…"}` with the new session in `Set-Cookie`. `410`: refused, expired, already used or not this phone's link. |
| POST | `/device-links/{id}/leave` | `{"ticket":"…"}`; `204`, also when repeated. The person cancelled on the phone, so the computer need not ask any more. Ends the link, also after a yes and while the session is being made. `410`: ended, already signed in, or not this phone's link. |

**Accounts with a key of their own** use the same routes with a box that is made after the yes. The computer starts with
`{"v":2,"verifier":"…"}` and no box. `claim` carries `"publicKey"` (65 bytes, 87 characters), which the computer reads in
the state of the link; `approve` is `{"number":"0421","publicKey":"…","box":"…"}`, and `finish` answers
`{"username":"lan","publicKey":"…","box":"…"}`. A phone that sends no `publicKey` gets `403` and the link stays as it was.

They answer `400` without that header, for an unusable body, and for requests that a
browser marks as coming from a page (`Sec-Fetch-Site`), `405` for other methods, `413`
for larger bodies and `415` for other content types. No request to them
redirects, and only the `200` of `finish` sets a cookie. A session the phone sends along
with it ends and is replaced.

A phone has 120 seconds to claim a link, then the person 60 seconds to say yes,
then the phone 60 seconds to finish. A link ends at once when the session that made
it signs out or is revoked in any way described under
[Credential and session lifecycle](#credential-and-session-lifecycle). The session
of a phone that is already signed in is independent of it. The block after too many
wrong passwords does not apply here, because no password is tried.

## Signed-in devices

One login is one device here: a browser, a desktop app, a phone. A user sees and ends only
their own. The home page shows the list, and so do the official apps.

`GET /my-devices` answers, never cached:

```json
{"version":1,"now":1767060000000,"devices":[
  {"id":"q0Vc2Xq3m7m1l0Jb3n5V1w","name":"RMX3301","kind":"android","system":"",
   "signedInAt":1766800000000,"lastUsedAt":1767059990000,"connected":true,"current":false}]}
```

| Field | Meaning |
| --- | --- |
| `now`, `signedInAt`, `lastUsedAt` | Milliseconds since 1970 by the server's clock. Show the others relative to `now`: the clock of the device may be wrong. |
| `id` | 22 characters, see below. |
| `name` | What the device calls itself, at most 64 characters, or empty. For a browser its product, such as `Chrome`. **It is text from another device:** never use it as markup. |
| `kind` | `windows`, `mac`, `linux`, `android`, `computer` (a desktop app that has not said more yet), `browser`, or empty. |
| `system` | Only for a browser: `windows`, `mac`, `linux`, `android`, `iphone`, `ipad`, `chromeos`, or empty. |
| `connected` | Whether it has an open socket of any kind right now. For a device with `held` only the one on `/filesharing` counts: a computer that goes to sleep closes nothing, and only there the server notices, after two to three minutes, that nobody answers. |
| `current` | The device that asks. It comes first, then those that are connected, then the last used. |
| `held` | `true` for an app that has once said `held` in the `features` of its `HELLO`: it can take [files that the server kept for it](#files-for-a-device-that-is-off). Missing for the others. |

`lastUsedAt` is the last request or the end of its last socket, whichever is later. The server
keeps the second one in memory only, so after a restart it can be too early until the device
connects again. The list shows no address and nothing of the session. Asking for it writes
nothing beyond what every request does for the session that asks.

The name comes from the sign-in with a code, or from `HELLO` on `/filesharing`, whichever was
last. A device that has said neither is described from its `User-Agent` when it signs in, or,
when that was before this version, at its next page or `/my-devices`. The session keeps it in
one attribute, `clipcascade.device`.

`DELETE /my-devices/{id}` answers `204`, or `404` when no such device is signed in to this
account (any more). `DELETE /my-devices` signs out all but the caller and answers `204`. Both
need the CSRF token (`403` without). For each device that is signed out:

- its session is gone from the store before the answer, and its cookies are worth nothing;
- its sockets on `/clipsocket`, `/p2psignaling`, `/filesharing` and `/sharing` close at once with
  `1008`, `Session revoked`. A place it held in a sharing room is given up, and the other side hears
  that it has left;
- a code for a phone that it was showing ends, also one that somebody has just said yes to. A phone
  that it let in earlier stays: it is a device of its own;
- files that the server kept for it are deleted, and so are [those that it has sent](#files-for-a-device-that-is-off) and
  nobody has taken yet. The devices that they were for are not told;
- the user's other devices on `/filesharing` get `SIGNED_OUT`, so that files which go straight
  between two devices stop as well.

A client that is closed with `Session revoked` should ask `/validate-session` at once. When that
is not `OK`, it should end direct connections too, say that this device was signed out, keep the
person's history, and wait for the person: a remembered password must not sign in by itself.
**The device still has the encryption key and its history.** Only a new password, and with it a new
key, helps when a device was lost.

### The id of a device

`id` is the same for as long as the device stays signed in, across restarts of the server and
changes of its name. Signing in again makes another one, also on the same device. It is
`base64url(first 16 bytes of SHA-256("clipcascade signed-in device v1\n" + session id))`, without
padding. The session id is random with 122 bits or more, so nobody can find it from this, and the
server accepts an `id` nowhere in place of a session. On the server any request or socket gets it
from `SignedInDevices.idOf(sessionId)`; a client finds its own in the entry with `current`. Data
that belongs to a device, such as a key wrapped for it, can be stored under this id. It is dead
once the id is missing from the list.

## Clipboard WebSocket protocols

First log in over HTTP, then send the authenticated session cookie with the
WebSocket upgrade request. Convert `http` → `ws` or `https` → `wss` and append the
endpoint to the server base URL. Preserve path casing. Origin checks use
`CC_ALLOWED_ORIGINS`. Only the configured mode's clipboard socket is registered. These are
native WebSockets; there is no SockJS endpoint or HTTP long-poll fallback.
The HTTP session supplies the principal: STOMP `login`/`passcode` headers are not
a substitute for the cookie. The current configuration does not require a CSRF
header inside a STOMP CONNECT frame.

### P2S: STOMP over `/clipsocket`

Use a STOMP-capable WebSocket library (the bundled desktop client advertises
STOMP versions `1.0,1.1`). A connection proceeds as follows:

1. Upgrade to `/clipsocket` with the session cookie.
2. Send `CONNECT`; await `CONNECTED` before subscribing or sending.
3. `SUBSCRIBE` with a unique subscription ID to `/user/queue/cliptext`, normally
   `ack:auto`.
4. `SEND` to `/app/cliptext` with `content-type:application/json` and a clipboard
   envelope as the body.
5. Process `MESSAGE` frames for your subscription and tolerate heartbeat newlines.
6. On disconnect, repeat CONNECT and SUBSCRIBE; subscription IDs are local to a
   connection. Handle `ERROR` frames without trying to parse them as clipboard JSON.

The server accepts `SEND` to `/app/cliptext` (legacy JSON) or `/app/clipbinary`
(negotiated CCB1 binary), and `SUBSCRIBE` only to `/user/queue/cliptext`.
Other send or subscription destinations are rejected. Both formats arrive on the
same subscription; distinguish binary messages by `content-type:application/octet-stream`.

Wire example (`\0` below means one NUL byte, not the two characters backslash/zero;
headers and the blank line use LF). Replace `host` with your server hostname:

```text
CONNECT
accept-version:1.2
host:localhost
heart-beat:0,20000

\0
```

```text
SUBSCRIBE
id:clipboard-0
destination:/user/queue/cliptext
ack:auto

\0
```

```text
SEND
destination:/app/cliptext
content-type:application/json

{"payload":"Hello from a client","type":"text"}\0
```

The last example is plaintext and interoperates with clients configured with
**encryption disabled**. For the default encrypted configuration use the encoding
section below. In real frames, there is no newline between the body and NUL.
When `content-length` is present it counts UTF-8 **body bytes**, excluding the
terminating NUL, not characters or the whole frame. JSON serialization must escape
embedded newlines/control characters. A stream parser must support multiple
frames per received chunk and frames split across chunks; use the declared length
when present and skip heartbeat newlines outside frames.

By default, the server emits a legacy JSON envelope to connected, subscribed
sessions of the **same username, including the sender**. Optional headers can
disable self-echo, select recipients, or advertise a receive-size limit; see below.
For legacy JSON it preserves `payload`, `type`, and `metadata`;
missing/null `type` becomes `text`. Missing metadata can serialize as `null`.
The routing identity comes from authentication, not a username inside the payload.
There is no message ID, sequence number, durable acknowledgement, or delivery
confirmation in the application envelope. `ack:auto` needs no client ACK. Do not
build exactly-once or offline-delivery assumptions on STOMP transport receipts.

The simple broker advertises `heart-beat:20000,0`. With the client's
`heart-beat:0,20000`, expect server heartbeats during idle periods at roughly
20-second intervals; server-required client heartbeats are disabled. If another
pair is negotiated, respect it. External broker deployments can differ.
Use scheduling/network tolerance when detecting missed heartbeats.

#### P2S transfer capabilities and recipient discovery

These optional **STOMP CONNECT headers** are connection-scoped, not HTTP upgrade
headers. Clients omitting them retain legacy behavior.

| Header | Value / behavior |
| --- | --- |
| `x-clipcascade-binary` | `ccb1` advertises binary receive support and permits recipient-targeted sends. Advertise it only if you can also receive legacy JSON. |
| `x-clipcascade-recipient-updates` | `1` requests JSON recipient snapshots on the clipboard subscription. Independent of binary support. |
| `x-clipcascade-no-self-echo` | `true` suppresses this sender's legacy JSON echo. Binary sends always exclude the sender. |
| `x-clipcascade-receive-limit` | Decimal integer bytes from `0` through `9007199254740991`, or `unlimited`. Missing/invalid values advertise no usable limit. Reconnect to change this header's value. |

Subscribe normally to `/user/queue/cliptext`. Opted-in clients receive a full
snapshot after subscription/membership changes and approximately every 20 seconds:

```json
{"_cc_control":"relay-recipients","version":1,"epoch":"<server epoch>","revision":1,"format":"ccb1","recipients":[{"id":"<STOMP session ID>","binary":true},{"id":"<legacy session ID>","binary":false}]}
```

Consume this reserved control before looking for clipboard fields or applying
receive-clipboard preferences. It contains no clipboard data or encryption keys.
On each connection, clear the old snapshot. Within that connection, accept only
the same nonempty epoch and increasing safe-integer revisions. Official clients
expire snapshots after 60 seconds. Validate the recipient array: at most 256
unique IDs, each matching `[A-Za-z0-9_-]{1,128}`, with boolean `binary` values.
Oversized/invalid recipient lists invalidate the cached plan. The server can send
257 entries to signal that the cache is too large to use.

When no usable pushed snapshot exists, `GET /clipbinary/recipients` returns the
same `format`/`recipients` fields without the control/version/epoch/revision fields.
It lists the user's connected STOMP sessions; the pushed snapshot tracks clipboard
subscriptions. Binary support is recorded once a binary-capable session subscribes.
These snapshots are not delivery guarantees: sessions can join or leave afterward.
If discovery is unavailable, unsupported, or invalid, send legacy JSON to
`/app/cliptext` without a recipient header. Official clients bound the HTTP lookup
to about three seconds; older servers need no changes to accept this fallback.

For a valid plan, partition recipients by `binary`. Send CCB1 only to binary
recipients and legacy JSON only to the others. On each SEND, set
`x-clipcascade-recipients` to that group's comma-separated session IDs; do not
send an empty group/header. This header requires the sender's CONNECT binary
opt-in, accepts at most 256 IDs and 32768 characters, and is required on
`/app/clipbinary`. Target IDs are restricted to the authenticated user's sessions.
Binary delivery additionally excludes the sender and non-binary sessions. Avoid
also broadcasting legacy JSON to everyone, which would duplicate binary delivery.
If binary content cannot be represented within the header/fragment bounds below,
official clients fall back to legacy JSON for those recipients too.

Include `metadata.contentSizeBytes` when the original size is known: UTF-8 text
bytes, encoded image file bytes, or the sum of file-content bytes, excluding
headers, Base64, JSON, and encryption overhead. It is optional for legacy JSON and
required for CCB1, with integer range `0..9007199254740991`. The relay uses a valid
size to skip recipients whose advertised limit is smaller. A legacy sender still
gets its own JSON echo unless it opted out or explicitly excluded itself via
recipient selection; this preserves older Android clients' send completion behavior.
Without a valid size, the relay cannot perform size-based filtering. Receivers
must check actual decoded size too; metadata is sender-supplied and unauthenticated.

### P2P: signaling over `/p2psignaling`

This socket exchanges JSON text messages without STOMP or NUL terminators.
The server creates one user room per authenticated username. Every connection
receives a fresh UUID peer ID, even when reconnecting from the same device.

```json
{"type":"ASSIGNED_ID","peerId":"<your peer UUID>"}
```

```json
{"type":"PEER_LIST","peers":["<your peer UUID>","<another peer UUID>"]}
```

`ASSIGNED_ID` is sent to the new connection before the handler broadcasts its
updated peer list. `PEER_LIST` includes yourself; array order is unspecified.
Lists are full snapshots, broadcast on connection and disconnection. Exclude
self, create connections for new peers, and dispose connections for removed peers.
There is no explicit JOIN, LEAVE, or fetch-peers command.

| Message | Sender → recipient | Required application fields |
| --- | --- | --- |
| `ASSIGNED_ID` | Server → new connection | `peerId`: string |
| `PEER_LIST` | Server → every connection in the user room | `peers`: array of strings |
| `OFFER` | Client → server → target peer | `fromPeerId`, `toPeerId`, `offer: {type:"offer", sdp:string}` |
| `ANSWER` | Client → server → target peer | `fromPeerId`, `toPeerId`, `answer: {type:"answer", sdp:string}` |
| `ICE_CANDIDATE` | Client → server → target peer | `fromPeerId`, `toPeerId`, `candidate: {candidate:string, sdpMid:string, sdpMLineIndex:integer}` |

Example offer and corresponding answer (SDP is abbreviated, not executable):

```json
{"type":"OFFER","fromPeerId":"peer-a","toPeerId":"peer-b","offer":{"type":"offer","sdp":"<complete local SDP>"}}
```

```json
{"type":"ANSWER","fromPeerId":"peer-b","toPeerId":"peer-a","answer":{"type":"answer","sdp":"<complete local SDP>"}}
```

```json
{"type":"ICE_CANDIDATE","fromPeerId":"peer-a","toPeerId":"peer-b","candidate":{"candidate":"candidate:1 1 udp 2130706431 192.0.2.10 50000 typ host","sdpMid":"0","sdpMLineIndex":0}}
```

The server routes only the three uppercase signaling types above, finds
`toPeerId` inside the authenticated user's room, and forwards the original JSON
unchanged. Missing/unknown targets and unknown types are silently ignored; there
is no error response or acknowledgement. It does **not** validate SDP or rewrite
or authenticate the supplied `fromPeerId`. Validate incoming sender/target IDs
against your current peer list and connection state. Malformed JSON can fail the
handler rather than producing a structured protocol error. Use text frames;
the handler also attempts to interpret binary frames as UTF-8 JSON.

#### WebRTC negotiation compatible with official clients

For each remote peer, maintain one `RTCPeerConnection`. Use the URL returned by
`/stun-url` as an ICE server URL when nonempty. The discovery API provides one
URL, not TURN credentials or a list of TURN servers. NAT/firewall conditions can
prevent direct connectivity; the server has no automatic TURN relay or P2S
fallback within a P2P deployment.

The official clients break offer collisions by comparing peer IDs
lexicographically: **the smaller peer ID initiates the offer**.

1. The initiator creates an ordinary reliable, ordered data channel named
   **`cliptext`**, then creates an offer and sets its local description.
2. Send the local SDP as `OFFER` to the larger peer ID. The answering client
   applies it as its remote description, creates and sets its local answer, and
   sends `ANSWER` back. The initiator applies that remote answer.
3. Accept the remote channel through the data-channel event on the answerer;
   do not create an extra channel there. Send nonempty ICE candidates through
   `ICE_CANDIDATE`. Do not send a null end-of-candidates marker to the desktop
   handler, which expects a candidate string. SDP can also contain gathered
   candidates (the desktop implementation sends its local description after
   setting it).
4. Queue early incoming candidates until the appropriate peer connection and
   remote description are ready. Apply only candidates/answers belonging to the
   current negotiation; stale messages can arrive after peer churn.
5. Wait for the data channel's `open` state before sending clipboard envelopes.
   Broadcast to each open remote channel. The server never relays these envelopes.

For recovery, official clients can replace a failed connection with a new offer;
this is a fresh negotiation, not necessarily an ICE-restart update on the old
connection. Close and replace stale peer state, preserve the smaller-ID initiator
rule, and avoid competing offers. On signaling reconnect, discard the old peer
ID, peer connections, and fragment buffers, then rebuild from the new assignment.

#### Data-channel heartbeat and fragmentation

Legacy messages on `cliptext` are JSON strings. CCB1-capable peers can also exchange
binary messages after negotiation. Ignore the following JSON control message
before looking for `payload`, `type`, or `metadata` (also accept the older minimal
form `{"_cc_keepalive":true}`):

```json
{"_cc_keepalive":true,"capabilities":{"version":1,"transferFormats":["ccb1"],"receiveLimitBytes":null}}
```

Official clients send this roughly every 20 seconds on idle/live channels. It is
not a clipboard update, does not require a reply, and does not replace WebSocket
ping/pong on the signaling connection. Current clients also send capabilities when
the data channel opens. Use binary only after that peer advertises version `1`
with `ccb1` in `transferFormats`; unknown/older peers receive legacy JSON.
`receiveLimitBytes` is `null` for unlimited or a safe nonnegative integer. Filter
each peer independently, update its limit from later controls, and clear its
capabilities on channel replacement/disconnection.

The legacy JSON clipboard envelope is the same as P2S, with fragmentation metadata:

```json
{
  "payload":"Hello",
  "type":"text",
  "metadata":{
    "id":"11111111-2222-4333-8444-555555555555",
    "isFragmented":false,
    "index":0,
    "totalFragments":1,
    "combinedRawPayloadSizeInBytes":5,
    "contentSizeBytes":5
  }
}
```

| Metadata field | Type | Meaning |
| --- | --- | --- |
| `id` | string | Fresh transfer UUID; identical across its fragments and recipients |
| `isFragmented` | boolean | Whether more than one fragment was generated |
| `index` | integer | Zero-based fragment position |
| `totalFragments` | integer | Total fragment count (one for an unfragmented message) |
| `combinedRawPayloadSizeInBytes` | integer | Legacy JSON: UTF-8 size of the complete serialized plaintext payload before encryption. CCB1: size of the complete inner CCB1 content container before encryption. Excludes the outer envelope and is not the original file byte count. |
| `contentSizeBytes` | integer, optional for legacy JSON | Original text/image/file-content bytes, excluding serialization/encryption overhead; required for CCB1. |

Legacy JSON sender algorithm:

1. Serialize the content into the payload string described below. Record its
   UTF-8 length for `combinedRawPayloadSizeInBytes`.
2. If encryption is enabled, encrypt the **whole string once** and serialize the
   nonce/ciphertext/tag object into the new payload string.
3. Split that string into chunks of at most **15360 UTF-8 bytes** (15 KiB), without
   splitting a Unicode character. This limit excludes the outer JSON envelope;
   escaping can make the actual channel message larger.
4. Send one JSON envelope per chunk, in increasing index order, with the same
   ID/type/count/size and an incrementing `index`. Unfragmented messages still use
   the complete metadata object. Do not send an empty `{}` metadata object to an
   official P2P client: it expects the fields above when metadata is present.
5. Use data-channel buffered-amount/backpressure support to avoid unbounded queued
   sends. Finish one transfer before starting another for best interoperability.

Legacy JSON receiver algorithm:

1. Drop keepalive messages. Check types, count/index bounds, transfer identity,
   and local byte/count limits before allocating buffers.
2. Collect fragments by transfer ID (and sending peer in your own implementation).
   Require consistent metadata and join payload strings in index order only when
   all parts exist. Then parse/decrypt the combined encrypted payload, if enabled.
3. Decode the plaintext according to `type`. Never decrypt individual fragments
   or JSON-parse a partial encrypted payload string.
4. Discard abandoned buffers on disconnect or timeout; desktop expires partial
   buffers after 60 seconds without fragment activity. Bound actual accumulated
   bytes as well as the sender-declared size.

Official clients also accept an unfragmented envelope with missing/null metadata.
For compatibility, send ordered fragments: their receive logic expects completion
when the last-index fragment arrives and can discard incomplete/interleaved
transfers. A newly copied/received clipboard value can cancel in-flight work;
there is no fragment retry, acknowledgement, resume, or transfer-cancel message.
With encryption disabled, the legacy string fragmenter emits no fragments for an
empty string, so do not depend on an empty legacy P2P payload to clear other
clients' clipboards. CCB1 has an inner container even for empty text and can carry it.

#### Signaling liveness and limits

The server periodically sends RFC 6455 **ping control frames** every 40 seconds.
The client must respond with **pong control frames** (browser stacks handle this
internally). The handler checks for a recorded pong older than 120 seconds and
closes the socket with code `1001` at a heartbeat check. Ordinary JSON traffic,
a newline, or a data-channel keepalive does not update this pong timestamp.

P2P connections exceeding the configured global/per-user limits close with
`1008` (policy violation); a missing authenticated principal also closes this way.
The optional per-connection signaling limiter is a token bucket: capacity and
refill per second both equal `CC_P2P_SIGNALING_RATE_LIMIT_PER_SEC`. Values `<= 0`
disable it. Excess nonempty messages are silently dropped, with no retry hint.
Avoid rapid reconnect/offer loops and bursts of redundant candidates.

## Sending files between two devices

`/filesharing` is a WebSocket that exists in both modes, next to the clipboard one. Signed-in
apps use it to find each other, to agree on a transfer, and to pass the files through the
server when they cannot connect directly. The [design](../docs/v1/FILE_SHARE.md) has the whole
protocol, including what the apps do between themselves. This is the server's part.

Text frames are JSON of at most 64 KiB. `HELLO` comes first, once, within 10 seconds:

```json
{"type":"HELLO","version":1,"name":"Lan's laptop","kind":"windows"}
```

`kind` is `windows`, `mac`, `linux`, or `android`. The server removes control characters from the
name, cuts it at 64 characters, and uses the kind when nothing is left.

`HELLO` may carry `"features":"resume folders"`: up to ten words of small letters and digits for what
an app can do beyond version 1. The server passes them on in `DEVICES` as they are, and leaves out
the field when there are none or they look different. The word `held` it also keeps for `/my-devices`.

`HELLO` may also carry `"session"`, 16 bytes in base64url that the app makes anew for each connection. `DEVICES` gives it
out beside `id`. The same name for a clipboard connection is the STOMP header `x-clipcascade-session` of `CONNECT` and
`"session"` in each entry of the list of recipients. See [KEYS.md](../docs/v1/KEYS.md), section 5.

| Frame | Direction | Meaning |
| --- | --- | --- |
| `{"type":"WELCOME","id":"<uuid>"}` | Server → client | Answer to `HELLO`: the connection's own device ID, new each time |
| `{"type":"DEVICES","devices":[{"id","name","kind","features"}]}` | Server → client | All devices of this user, itself included, after each change; order is unspecified. `features` only where there are any |
| `{"type":"MESSAGE","to":"<id>","body":<JSON>}` | Client → server | Passes `body` on to one device of the same user |
| `{"type":"MESSAGE","from":"<id>","body":<JSON>}` | Server → client | `from` is set by the server; one the sender wrote is dropped |
| `{"type":"GONE","id":"<id>"}` | Server → client | The device a message or binary frame named is not there |
| `{"type":"SIGNED_OUT","id":"<id>"}` | Server → client | The user has [signed this device out](#signed-in-devices). It comes before the `DEVICES` without it. End every transfer with it, direct ones too, and do not wait for it to come back |
| `{"type":"HELD"}` | Server → client | Something has changed about files that are kept for this device or that it has sent: ask `GET /held` |
| `{"type":"RELAY_REFUSED","transfer":"<uuid>","limitBytes":N,"usedUp":"transfer"}` | Server → client | Sent once when a transfer passes the limit; its later frames are dropped. `usedUp` is `day` or `month` when a [budget](#how-much-the-server-passes-on) is used up instead |

A binary frame is `target ID (16 bytes) | transfer ID (16 bytes) | record`, at most 300 KiB in all.
The server replaces the target's ID by the sender's and passes it on. It counts each record
without its 17 bytes of type and tag, and allows 64 KiB on top of the limit for the records around
the files, so files of exactly `CC_FILE_RELAY_LIMIT_MiB` still pass.

The server ignores frames it does not understand. It closes the socket with:

| Code | When |
| --- | --- |
| `1001` | Nothing came from the client for 120 seconds, not even an answer to the ping sent every 40 seconds |
| `1008` | `Session revoked`, `HELLO expected` (missing, late, or not valid), or `Too many connections` |
| `1009` | A frame was too large |
| `1013` | `Too slow`: more than 8 MiB were waiting for this client |

These connections are not counted as devices or online users. `CC_MAX_WS_CONNECTIONS_PER_USER`
and `CC_MAX_WS_GLOBAL_CONNECTIONS` apply to them in both modes, counted apart from clipboard ones.

## Files for a device that is off

The server can keep files for a device that is signed in but not connected. The sending device seals them, so the server
sees who sends, when, and how much, and nothing else. [HELD.md](../docs/v1/HELD.md) has the format, all routes with their
answers and refusals, and what the apps do. In short:

1. `POST /held` with an id that the sender makes up, the `id` of the receiver from `/my-devices`, a sealed note and the size.
   The room for all of it is taken from now on.
2. `PUT /held/{id}/records/{n}` with 1 to 8 whole records. The server answers with how many it has. `409` says the same when
   `n` is another number, so a sender can always go on where the server is.
3. `POST /held/{id}/ready`. The receiver gets `HELD` on `/filesharing`, or finds the parcel in `GET /held` when it connects.
4. `GET /held/{id}/records/{n}?count=8`, then `POST /held/{id}/taken`. The content is deleted at once.

Only the login that sent a parcel can add to it or delete it, and only the login that it is for can read it. Everybody else
gets the answer for a parcel that is not there. A parcel is deleted 24 hours after `ready`, one that is not finished an hour
after its last record, or 10 minutes after `POST /held` when none has come, and all of them when the login of the receiver
ends. When the login of the sender is ended by another one or by a new password, what waits goes too; when a device signs
itself out, it stays. The rows are in the table `held_parcels`, the content in
`CC_HELD_FILES_DIR`. The two belong together, and what has no partner is deleted when the server starts and every minute.

## Links for people without an account

With `CC_LINKS_ENABLED=true` the same kind of parcel can be downloaded by whoever has a link, or be sent by them.
[HELD.md, section 6](../docs/v1/HELD.md#6-links) has all routes with their answers and refusals, and `held-core.js` is the
implementation of the pages. In short:

- **To download:** `POST /held` with `"kind":"link"`, `seconds` and `downloads` instead of `to`, then as above. The link is
  `/get#1,{id},{secret}`. The page reads `GET /open/links/{id}`, takes one download with `POST /open/links/{id}/downloads`,
  fetches `GET /open/links/{id}/records/{n}?count=8` with the ticket from there in `X-Ticket`, and says
  `DELETE /open/links/{id}/downloads` when it has everything.
- **To send:** `POST /inboxes`. The link is `/give#1,{id},{public key}`. The page reads `GET /open/inboxes/{id}` and says
  `POST /open/inboxes/{id}/parcels`; with the ticket from there follow `PUT …/parcels/{parcel}/records/{n}` and
  `POST …/parcels/{parcel}/ready`. The device that made the link finds the parcel in `forMe` of `GET /held` as `"kind":"inbox"`.

None of the public routes makes or reads a session. `Origin`, when it is there, must be this server. An id that is unknown,
wrong or over is always the same `404` `{"reason":"gone"}`. An address may begin 60 downloads and uploads in 10 minutes and
have four requests with content at a time. What is fetched and sent counts as traffic of the account that made the link. An
inbox ends with the login that made it; a link to download stays until its time or its downloads are over, or somebody
deletes it, and goes with the account.

## Sharing with someone without an account

`/sharing` is a public WebSocket, the same in both modes, that exists only with
`CC_SHARE_ENABLED=true`. Two devices meet in a room and then speak to each other through it;
everything after the handshake is encrypted between the two. The
[design](../docs/v1/SHARE.md) has the whole protocol, `share-core.js` is the implementation, and
[share_vectors.json](../docs/v1/share_vectors.json) has numbers to check another one against. This is the
server's part. Rooms are in memory only, and none of `/share`, `/share-info` and `/sharing` makes a session.

A session cookie is recognised but not needed. The socket then ends with that login (`1008`,
`Session revoked`). A browser's `Origin` must have the host and port of this server;
`CC_ALLOWED_ORIGINS` does not widen that. Clients that are not browsers send no `Origin`. Other
origins get `403`, and `404` answers when the feature is off.

A server that has no place for one more answers the upgrade with `429`, or `503` when it is full, and `Retry-After`. A web page
does not learn that, so `/share-info` says it for the same address right now and for 30 seconds afterwards:
`"refuses":"crowded|often|traffic|full","minutes":1`.

Text frames are JSON of at most 16 KiB:

| Frame | Direction | Meaning |
| --- | --- | --- |
| `{"type":"HOST","version":1}` | Client → server | Asks for a room |
| `{"type":"HOST","version":1,"resume":"<22 characters>"}` | Client → server | Asks for the same room on another connection, as long as the host has not answered a guest. Gets a new room when there is none any more |
| `{"type":"ROOM","code":"357452","id":"<22 characters>","resume":"<22 characters>","expiresInSeconds":600}` | Server → host | The six digits to type, the ID for the link and the QR code, and the secret with which only the host gets the room again |
| `{"type":"EXPIRED"}` | Server → host | Nobody came within 10 minutes |
| `{"type":"JOIN","version":1,"code":"357452"}`, or `"id"` in place of `"code"` | Client → server | Enters a room. The code and the ID end with it |
| `{"type":"AWAY","seconds":60}` | Server → guest | The room is there, but the host's connection is not. `PEER` follows when it is back in time, otherwise `{"type":"NO_ROOM","away":true}`; the code still works |
| `{"type":"NO_ROOM"}` | Server → client | No such room. Wrong digits count as a wrong try |
| `{"type":"TOO_MANY","minutes":7,"reason":"wrong"}` | Server → client | Even the right code is refused until then. `reason` is `wrong` (wrong digits) or `paused` (digits are paused for everybody), when IDs still work, or `joins` or `traffic`, when this address can do nothing |
| `{"type":"PEER","relayLimitBytes":0}` | Server → both | Someone joined, or the host is back; the guest then begins again. How many bytes the server passes on for the two, `-1` without a limit. `"usedUp":"day"` or `"month"` when it is 0 because of a budget |
| `{"type":"SIGNAL","body":<JSON>}` | Both | Passed on to the other side, with the whole number `"i"` when there is one |
| `"holds":true` in `HOST` and `JOIN` | Client → server | This app can go on after its connection broke. When both can, each finds a secret of its own as `"resume"` in its `PEER`, and the server keeps the place of either one for 60 seconds. The other one gets `AWAY` meanwhile and `LEFT` afterwards. Not any more once a binary frame was passed on |
| `"stays":true` beside `"holds"` | Client → server | This app can also go on after the two were connected. When both can, `PEER` has `"seconds":120`: the place is kept for 2 minutes, also after binary frames were passed on. `BACK` then has `"relayedBytes"`, what counts already for the limit, and `"signalsLeft"`, the bytes left for `SIGNAL`; `LEFT` has `"away":true` when only the time was over |
| `{"type":"HOST","version":1,"holds":true,"paired":true,"resume":"…"}`, `{"type":"JOIN","version":1,"holds":true,"resume":"…"}` | Client → server | Back in that place on another connection. When it is too late, a host gets a `ROOM` and a guest gets `NO_ROOM` |
| `{"type":"BACK","relayLimitBytes":0}` | Server → both | The two have a connection again. What was on its way may be lost, see the design |
| `{"type":"REJECT"}` | Host → server | Sends the guest away, who gets `{"type":"REJECTED"}`; the host gets a new `ROOM` |
| `{"type":"LEAVE"}` | Client → server | Ends the room, also when the place of the other side is being kept, which then finds no room. The other side gets `{"type":"LEFT"}`, also when a socket closes whose place is not kept |
| `{"type":"RELAY_REFUSED","limitBytes":N,"usedUp":"pair"}` | Server → both | Sent once when the limit of the pair, the `day` or the `month` is used up; later binary frames are dropped |

A binary frame of at most 300 KiB goes to the other side unchanged. The limit is for one pair, both
directions together, and is the larger one of the two people: `CC_FILE_RELAY_LIMIT_MiB` for someone
who is signed in, `CC_SHARE_GUEST_RELAY_MiB` for a guest. A frame counts as 256 bytes at least, and
0.1 % and 64 KiB are allowed on top for what surrounds the files.

| Limit | Value |
| --- | --- |
| Wrong digits from one address | 20 in 10 minutes; IDs still work |
| Wrong digits on the whole server | 300 a minute, then nobody can join with digits for a minute; IDs still work |
| Joins from one address, right or wrong | 30 a minute, 300 an hour |
| New connections from one address | 120 a minute, refused ones included |
| Open sockets of one address | 40, or 60 for someone signed in. One that is paired and relays nothing counts a quarter. A closed one counts until the container has let go of it, 6 seconds at most. All IPv6 addresses of one /64 count as one |
| Rooms | 2,000, pairs included; 40 of one address in which somebody is away |
| Sockets | 4,500, or fewer on a small server: at most a quarter of the Java heap |
| Text frames of one socket | 300 a minute |
| `SIGNAL` frames of one room | 128 KiB in all, counted as received and as sent, also when guests are sent away. With `"stays"` on both sides as much again within 5 minutes, while the address has something left |
| What one connection uses for anything that is not passed on: its own frames, pings with their answers, frames for nobody | 64 KiB, and as much again every 10 minutes; 64 bytes are added for each frame |
| All of that and the `SIGNAL` frames of one address | 4 MiB, and as much again every 10 minutes; after 128 MiB in a day every 40 minutes. Then nothing new begins for a few minutes, pairs go on |
| Request threads that read here at one moment | 96 of 400, 8 for one address; the others are read a moment later |
| One piece of 16 KiB to a client | 15 seconds |
| Without a room | 30 seconds |
| Waiting for a slow client | From 512 KiB on the server stops reading from the other side, with many slow ones from 64 KiB on. Last resort: 8 MiB, and an eighth of the heap for everybody together, then whoever takes up most is closed |

Behind a proxy, addresses are read as under [Where a request comes from](#where-a-request-comes-from).

| Code | When |
| --- | --- |
| `1001` | Nothing came from the client for 120 seconds, not even an answer to the ping sent every 40 seconds |
| `1008` | `Too many messages`, `Too much data`, `HOST or JOIN expected`, `Another version`, or `Session revoked` |
| `1009` | A frame was too large |
| `1013` | `Full`: no more rooms; or `Too slow` |

The log gets only counts, every 10 minutes.

### How much the server passes on

Two budgets count for `/filesharing` and `/sharing` together, on top of the limit for each transfer or pair:
`CC_FILE_RELAY_DAILY_MiB` for each account and day, and `CC_RELAY_MONTHLY_GiB` for the whole server and month, from midnight in `CC_TIME_ZONE`.
Every binary frame counts twice, as received and as sent. Files for a device that is off count once when they come and once
when they go; their receiver is refused only after it has fetched them twice. The sums are written to the table `relay_usage` once a minute and when
the server stops. The month also has what goes over `/sharing` without being relayed. Direct transfers need none of this and go on when a budget is used up.

### Pages and files for everybody

Without a sign-in one address loads 72 MiB of pages, scripts and pictures, and as much again every two hours. After that `429` with
`Retry-After` answers. Scripts and styles that a page names with a hash are kept by browsers for good, pictures for a month,
everything else is asked for again and answered with `304`.

## Finding a server at home

With `CC_DISCOVERY_ENABLED=true`, for servers used at `http://` and an IPv4 address of 10.0.0.0/8, 172.16.0.0/12 or
192.168.0.0/16. The full rules and what they protect from: [`docs/v1/GROUP3.md`](../docs/v1/GROUP3.md). Examples of right
and wrong messages: [`docs/v1/find_vectors.json`](../docs/v1/find_vectors.json).

1. Send `{"q":"clipcascade","v":1,"n":"<16 random bytes as base64url>","pad":"…"}` over UDP to port 8765 of the broadcast
   address. 200 to 1,024 bytes; pad to at least 256.
2. Servers answer the sender with `{"a":"clipcascade","v":1,"n":"<the same>","name":"…","id":"…","port":8080,"https":false,"version":"…"}`.
   The server's address is where the answer came from. Drop answers with another `n` and from outside the own network.
   At most one answer a second for each address, ten altogether.
3. **Anybody can answer.** Ask `GET http://<address>:<port>/server-identity?n=<new nonce>` with `X-ClipCascade-Find: 1`,
   without cookies, without following redirects. `publicKey` is a P-256 key (SubjectPublicKeyInfo, base64url), `id` the
   base64url SHA-256 of it, `signature` ECDSA with SHA-256 (DER, base64url) over
   `clipcascade server v1\n<nonce>\nhttp://<address>:<port>`. Build that text yourself, from the address you connected to and
   always with the port. Never take it from the answer.
4. A proof says that the holder of this key is at this address. Keep the `id` after a successful sign-in, and send the session
   to a new address only after the kept `id` has been proven there. For a first sign-in it says nothing about whose server
   it is: show the address and let the person choose.

## Clipboard payload encoding and encryption

These are **client interoperability conventions**, not server-side content
validation. The P2S server relays legacy payload strings or CCB1 bytes and does not
encrypt, decrypt, inspect image bytes, or save uploaded files. It validates the
binary outer header and recipient selection, but cannot authenticate encrypted
content. P2P signaling does not see clipboard content at all.

### Legacy JSON envelope

| Field | Type | Contract |
| --- | --- | --- |
| `payload` | string | Serialized plaintext content or a serialized encrypted object; never a nested object |
| `type` | string | Official values are lowercase `text`, `image`, `files`; send explicitly |
| `metadata` | object or null, optional | Original-content size and/or P2P fragmentation fields above; passed through by P2S |

Do not infer encryption from the type: the type stays `text`, `image`, or `files`
even when encrypted. There is no encryption flag, algorithm version, key ID,
compression field, timestamp, MIME field, or sender-device ID in the legacy JSON
envelope. CCB1 has an explicit encryption flag, as described below. Unknown
types/custom metadata have no official client behavior.

### Plaintext content formats

| Type | Plaintext payload string | Example / notes |
| --- | --- | --- |
| `text` | Original text | No Base64; preserve Unicode and line breaks |
| `image` | Standard Base64 of encoded image file bytes | No `data:image/...;base64,` prefix. Desktop preserves an existing image format or uses PNG; use PNG for broad compatibility. Not raw pixel bytes. |
| `files` | JSON string mapping base filenames to standard Base64 file contents | No ZIP, multipart upload, path hierarchy, or download URL |

Plaintext file envelope containing `hello.txt` with five bytes `Hello`:

```json
{"payload":"{\"hello.txt\":\"SGVsbG8=\"}","type":"files"}
```

Parse the outer JSON first, then parse `payload` as JSON for `files`; Base64-decode
each value separately. File keys are names such as `hello.txt`, not paths.
Official desktop and Android senders rename duplicate basenames, for example
`report.txt` and `report (1).txt`, avoiding case-insensitive name collisions.
For an alternative receiver, constrain saves to its selected download directory,
reject path separators/traversal names, and resolve existing-file conflicts before
writing. Clipboard peers supply these names; the server does not sanitize them.
Feature support and clipboard permissions vary by platform; receiving data does
not guarantee an OS clipboard update or an automatic file save.

### Encryption derivation and legacy wire representation

All clients sharing data must agree on the exact username, original password,
extra salt, iteration count, and encryption-enabled setting. Defaults in desktop
and mobile are encryption enabled, `664937` iterations, and empty extra salt.
These values are local configuration and are not stored/distributed by this API.

```text
loginCredential = lowercaseHex(SHA3-512(UTF8(originalPassword)))
key = PBKDF2-HMAC-SHA256(
    password = UTF8(originalPassword),
    salt = UTF8(username + originalPassword + extraSalt),
    iterations = configuredIterations,
    outputLength = 32 bytes
)
```

Concatenation has **no delimiter**. Do not substitute the login digest as the
PBKDF2 password, trim the extra salt, or add Unicode normalization.

Encrypt UTF-8 bytes of the serialized plaintext payload with AES-256-GCM using
that 32-byte key and a fresh random nonce for **every** encryption. No additional
authenticated data (AAD) is supplied. The authentication tag is 16 bytes.
The desktop's PyCryptodome call generates a nonce (normally 16 bytes); nonce length
is carried by the decoded field, so do not hard-code a 12-byte receive-only
assumption. Preserve the supplied nonce length when decrypting.

Encode nonce, ciphertext, and tag separately with standard padded Base64, then
JSON-serialize this object **into a string** for the outer `payload`:

```json
{"nonce":"<Base64 nonce>","ciphertext":"<Base64 ciphertext>","tag":"<Base64 16-byte authentication tag>"}
```

If your crypto API returns ciphertext with its tag appended, split the final 16
bytes before encoding. Reverse that step for an API expecting a combined input.
Verify authentication before decoding or applying plaintext. Do not silently fall
back to plaintext if decryption fails. The outer `type` and `metadata` are not
included as GCM AAD by the official clients.

Python implementation compatible with the desktop format (`pycryptodome`):

```python
import base64
import hashlib
import json
from Crypto.Cipher import AES


def derive_key(username, original_password, extra_salt="", rounds=664937):
    return hashlib.pbkdf2_hmac(
        "sha256",
        original_password.encode("utf-8"),
        (username + original_password + extra_salt).encode("utf-8"),
        rounds,
        dklen=32,
    )


def encrypt_payload(plaintext, key):
    cipher = AES.new(key, AES.MODE_GCM)  # Fresh random nonce each call.
    ciphertext, tag = cipher.encrypt_and_digest(plaintext.encode("utf-8"))
    return json.dumps({
        "nonce": base64.b64encode(cipher.nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        "tag": base64.b64encode(tag).decode("ascii"),
    })


def decrypt_payload(payload, key):
    obj = json.loads(payload)
    parts = {name: base64.b64decode(obj[name], validate=True)
             for name in ("nonce", "ciphertext", "tag")}
    cipher = AES.new(key, AES.MODE_GCM, nonce=parts["nonce"])
    return cipher.decrypt_and_verify(parts["ciphertext"], parts["tag"]).decode("utf-8")


# Reuse username and raw_password from the login example.
# key = derive_key(username, raw_password)
# body = json.dumps({"payload": encrypt_payload("Hello", key), "type": "text"})
```

For legacy JSON, the complete transformation order is:

```text
Send: content → serialize to string → encrypt if enabled → fragment if P2P
      → wrap each payload string in an envelope → JSON → transport
Receive: transport → JSON envelope → reassemble if P2P → decrypt if enabled
         → decode text/image/files → update clipboard
```

### Reproducible encryption test vector

Use this fixed nonce **only in a test**; production encryption must generate a
fresh nonce. These values let a client in another language check the two password
derivations and AES-GCM encoding independently of a running server.

| Input | Value |
| --- | --- |
| Username | `alice` |
| Original password | `correct horse battery staple` |
| Extra salt | Empty string |
| Iterations | `664937` |
| Plaintext | `Hello 👋` (UTF-8, no trailing newline) |
| Nonce, hexadecimal | `000102030405060708090a0b0c0d0e0f` |

Expected login SHA3-512 digest:

```text
4b65d7b7acc886f9add07db3a5d42bf0032fe0109a1fd56f623c7093e8a59689f9246918a4f388034ddf393231eaba0742b3dc1840e4556270a729ce56098f35
```

Expected PBKDF2 key, hexadecimal (32 bytes):

```text
c6ffb459a9770f48246286649e2a7c5ed604796c0bb5319fb9064bfacb2595f5
```

Expected inner encryption object (JSON key order/whitespace may differ):

```json
{
  "nonce": "AAECAwQFBgcICQoLDA0ODw==",
  "ciphertext": "IKDCfNQa/57thQ==",
  "tag": "AaeI3kpRaOCTKz8b/Pusmw=="
}
```

Serialize this object into a string for `payload`; do not send it as an object.

### CCB1 binary content, encryption, and framing

CCB1 is optional. A legacy-only client can continue using the JSON conventions
above without opting into binary or recipient controls. New clients must retain
legacy support for older clients and servers; the relay does not transcode formats.

Both the outer transport envelope and inner content container use this byte layout:

| Bytes | Meaning |
| --- | --- |
| `0..3` | ASCII magic `CCB1` (`43 43 42 31` in hexadecimal) |
| `4..7` | Unsigned 32-bit big-endian length of the UTF-8 JSON header |
| Next `headerLength` bytes | JSON object, at most 65536 bytes |
| Remaining bytes | Opaque payload bytes |

Reject a wrong magic, truncated prefix/header, non-object JSON header, or header
length above 65536. Lengths count encoded bytes, not characters. No NUL terminator
belongs to CCB1 itself; STOMP still has its own frame terminator.

**Inner content container:** serialize original content without Base64:

| Type | Inner header | Inner payload bytes |
| --- | --- | --- |
| `text` | `{"type":"text","files":null}` | UTF-8 text; preserve leading `U+FEFF`, line breaks, and empty strings |
| `image` | `{"type":"image","files":null}` | Encoded image file bytes, not raw pixels |
| `files` | `{"type":"files","files":[["hello.txt",5],["empty.txt",0]]}` | File bytes concatenated in exactly the header's file-entry order |

File lengths are nonnegative integers. Reject duplicate or empty names, `/`, `\\`,
NUL, `.` and `..`, lengths exceeding the remaining content, and trailing content
not described by the file list. Empty files are valid. Require the inner `type`
to match the outer envelope's `type`. Check the actual content byte total against
the local receive limit, independently of the advertised metadata size.

**Encryption:** derive the same 32-byte key described above. If enabled, encrypt
the **entire inner CCB1 container once** with AES-256-GCM, no AAD, a fresh nonce,
and a 16-byte authentication tag. Replace the inner container with these bytes:

```text
one-byte nonce length N | N nonce bytes | 16 tag bytes | ciphertext bytes
```

Official receivers accept nonce lengths from 8 through 32 bytes. Verify the tag
before parsing or exposing decrypted content. Unlike legacy encrypted JSON, there
is no Base64 or nonce/ciphertext/tag JSON object. Encrypting the inner container
authenticates the content type and file boundaries. Outer routing/size metadata
remains outside that authenticated plaintext.

**Outer transport envelope:** its JSON header contains:

```json
{"type":"text","metadata":{"contentSizeBytes":5},"encrypted":false}
```

`type` must be `text`, `image`, or `files`; `encrypted` must be a boolean matching
the receiver's encryption setting. `metadata.contentSizeBytes` is required and is
the original content byte count, excluding both containers and encryption overhead.
The outer payload is the complete inner container or encrypted bytes above, except
when carrying a P2P fragment. The envelope header is always visible to the relay.

**P2S:** send the complete outer CCB1 envelope as the byte body of one STOMP SEND
to `/app/clipbinary`, with `content-type:application/octet-stream`, the exact body
byte `content-length`, and `x-clipcascade-recipients` as described earlier. Use a
byte-safe STOMP implementation because the body can contain NUL or non-UTF-8 data.
The server forwards the bytes with the same content type to the existing
`/user/queue/cliptext` subscription. It rejects fragmented relay envelopes; P2S has
no application-level reassembly. WebSocket messages can carry portions of the
STOMP stream, so receivers must parse across message boundaries.

**P2P:** split the complete inner/encrypted bytes into chunks of at most 15360
bytes, then wrap **each chunk** in an outer CCB1 envelope with the full metadata:

```json
{"type":"text","encrypted":false,"metadata":{"id":"<transfer UUID>","isFragmented":false,"index":0,"totalFragments":1,"combinedRawPayloadSizeInBytes":42,"contentSizeBytes":5}}
```

The `42` above is illustrative: calculate `combinedRawPayloadSizeInBytes` from
the actual inner CCB1 container **before encryption**. JSON header serialization
affects this value. All fragments share the same ID, type, encryption flag, count,
and original-content size. `totalFragments` is `1..65536`; `index` is zero-based;
`isFragmented` must equal `totalFragments > 1`. Even a single-fragment binary P2P
message carries this metadata. Send binary data-channel messages in index order.
Use independent backpressure for each recipient so a stalled peer does not block
the others. Cancel superseded local work rather than mixing revisions.

On receive, require fragment zero to start a transfer, consistent metadata and
sending peer, and consecutive indices. Bound allocation and accumulated bytes;
official binary reassembly allows at most `contentSizeBytes + 65536 + 64` bytes
for the inner header and encryption overhead. Reassemble the opaque payload bytes
before decrypting or parsing the inner container. Expire abandoned transfers and
ignore tails of canceled transfers. If a sender's inner header exceeds 65536 bytes
or binary fragmentation would exceed 65536 chunks, use legacy JSON for that peer.

Minimal encoder using the encryption helpers/key derivation above:

```python
import json
import struct
from Crypto.Cipher import AES


def pack_ccb1(header, payload):
    encoded = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) > 65536:
        raise ValueError("CCB1 header too large")
    return b"CCB1" + struct.pack(">I", len(encoded)) + encoded + payload


def ccb1_text_frame(text, key=None):
    content = text.encode("utf-8")
    raw = pack_ccb1({"type": "text", "files": None}, content)
    if key is not None:
        cipher = AES.new(key, AES.MODE_GCM)
        ciphertext, tag = cipher.encrypt_and_digest(raw)
        raw = bytes([len(cipher.nonce)]) + cipher.nonce + tag + ciphertext
    return pack_ccb1({
        "type": "text",
        "metadata": {"contentSizeBytes": len(content)},
        "encrypted": key is not None,
    }, raw)


# After capability discovery, use this as the binary STOMP body, with recipient headers.
# frame = ccb1_text_frame("Hello", derive_key(username, raw_password))
```

### Echo and clipboard-loop suppression

The server has no content deduplication or conflict resolution. New official
clients disable their JSON self-echo; binary sends never echo. Older servers can
still echo JSON, so official clients also track their own encrypted nonce/tag
envelopes to distinguish echoes without retaining clipboard contents. A legacy
client omitting the no-self-echo opt-in should continue handling its own echo.

Official clients track a hash of the content type, file boundaries where relevant,
and original content bytes before send and before applying received content.
Desktop uses xxHash64; mobile uses xxHash32. These hashes
are local and are not sent, so an alternative client need not use the same hash
function. Compare content before encryption: random nonces make ciphertext change
on every encryption. Update your local suppression state before writing the OS
clipboard and avoid immediately retransmitting the received value.

### Minimal authenticated P2S send/receive example

Install `requests`, `websocket-client`, and `pycryptodome` in your own Python
virtual environment. Run the login example first, then the encryption helper
block, then this block in the same script. It sends one encrypted text update
and prints the first received text update (usually its own echo). This is a
protocol smoke test, not an OS clipboard monitor. All participating clients must
use the same encryption settings; change `cipher_enabled` and derivation parameters
here to match them. The example rejects P2P deployments instead of speaking the
wrong protocol.

```python
import json
import time
from urllib.parse import urlsplit, urlunsplit
import websocket


def authenticated_json(path):
    response = session.get(base + path, allow_redirects=False, timeout=15)
    if response.status_code != 200:
        raise RuntimeError(f"{path}: HTTP {response.status_code}")
    if "application/json" not in response.headers.get("Content-Type", ""):
        raise RuntimeError(f"{path}: expected JSON; check session")
    return response.json()


if authenticated_json("/server-mode")["mode"] != "P2S":
    raise RuntimeError("This example requires a P2S server")
max_size = authenticated_json("/max-size")["maxsize"]
cipher_enabled = True
key = derive_key(username, raw_password) if cipher_enabled else None
parts = urlsplit(base.rstrip("/"))
ws_url = urlunsplit(("wss" if parts.scheme == "https" else "ws",
                    parts.netloc, parts.path + "/clipsocket", "", ""))
# Ask requests to select cookies with the correct path/domain/Secure scope.
upgrade = session.prepare_request(requests.Request("GET", base + "/clipsocket"))
cookie_header = upgrade.headers.get("Cookie", "")
ws = websocket.create_connection(
    ws_url, cookie=cookie_header,
    origin=f"{parts.scheme}://{parts.netloc}", timeout=15,
)


def send_frame(command, headers, body=""):
    headers = {**headers, "content-length": str(len(body.encode("utf-8")))}
    wire = command + "\n" + "\n".join(f"{k}:{v}" for k, v in headers.items())
    ws.send(wire + "\n\n" + body + "\x00")


def frames():
    # Incremental parser for this example's LF-delimited STOMP 1.1 frames.
    # A production STOMP library should also handle CRLF and header escaping.
    buffer = b""
    while True:
        chunk = ws.recv()
        if not chunk:
            raise RuntimeError("WebSocket closed")
        buffer += chunk.encode("utf-8") if isinstance(chunk, str) else chunk
        while True:
            buffer = buffer.lstrip(b"\n")  # Ignore idle heartbeat bytes.
            split = buffer.find(b"\n\n")
            if split < 0:
                break
            lines = buffer[:split].decode("utf-8").split("\n")
            headers = dict(line.split(":", 1) for line in lines[1:])
            start = split + 2
            if "content-length" in headers:
                length = int(headers["content-length"])
                if length < 0:
                    raise RuntimeError("Invalid STOMP content-length")
                end = start + length
                if len(buffer) <= end:
                    break
                if buffer[end] != 0:
                    raise RuntimeError("Missing STOMP terminator")
            else:
                end = buffer.find(b"\x00", start)
                if end < 0:
                    break
            body = buffer[start:end].decode("utf-8")
            buffer = buffer[end + 1:]
            yield lines[0], headers, body


try:
    send_frame("CONNECT", {"accept-version": "1.1", "host": parts.hostname,
                           "heart-beat": "0,20000"})
    incoming = frames()
    command, headers, body = next(incoming)
    if command != "CONNECTED":
        raise RuntimeError(f"Expected CONNECTED, received {command}: {body}")
    send_frame("SUBSCRIBE", {"id": "clipboard-0",
                              "destination": "/user/queue/cliptext", "ack": "auto"})
    plaintext = "Hello from an alternative client 👋"
    if len(plaintext.encode("utf-8")) > max_size:
        raise RuntimeError("Text exceeds server clipboard limit")
    payload = encrypt_payload(plaintext, key) if cipher_enabled else plaintext
    send_frame("SEND", {"destination": "/app/cliptext",
                         "content-type": "application/json"},
               json.dumps({"payload": payload, "type": "text"}))
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        ws.settimeout(max(0.1, deadline - time.monotonic()))
        command, headers, body = next(incoming)
        if command == "ERROR":
            raise RuntimeError(body)
        if command == "MESSAGE":
            envelope = json.loads(body)
            if envelope.get("type", "text") == "text":
                value = envelope["payload"]
                print(decrypt_payload(value, key) if cipher_enabled else value)
                break
    else:
        raise RuntimeError("No text update received")
finally:
    ws.close()
```

This script closes the socket but leaves the HTTP login valid. To end that login,
use `session.post(base + "/logout", allow_redirects=False, timeout=15)` with the
CSRF header already set by the login example. For a continuously running client,
use a complete STOMP library, negotiated heartbeat deadlines, bounded input
buffers, retry/backoff, and the clipboard-loop suppression described above.

## Size limits and deployment configuration

`GET /max-size` reports the configured base size in bytes; default is `1048576`.
`GET /max-message-size` reports the same size in MiB, **floored to two decimal
places**. Use the byte value for calculations, especially for small limits.

For P2S, official clients check text UTF-8 bytes, encoded image file bytes, or
cumulative raw file bytes against the base limit before serialization. The server
sets WebSocket text/binary buffer limits, STOMP message/buffer limits, and Jackson's
JSON string limit to **twice the base size** to allow encoding overhead. The native
Tomcat blocking-write stall timeout is 60000 ms. Spring's whole-send time limit
is `2147483647` ms (about 24.8 days), while its per-session send-buffer protection
remains enabled. These are separate from any broker/proxy timeouts. The server
does not separately reject a decoded clipboard payload at the base limit in the
message handler. JSON escaping, Base64, encryption,
filenames, and framing can still exceed the transport ceiling. Sending near the
limit can close a socket rather than return an HTTP `413` or structured JSON error.
P2S has no application-level fragment reassembly; do not reuse P2P fragment envelopes
to bypass its limit when communicating with official clients.

For P2P, these base-size discovery endpoints still return configured values, but
clipboard data bypasses the server. Official desktop switches its server clipboard
limit to `-1` in this mode and relies on local limits. The P2S buffer configuration
is conditional and does not configure the P2P signaling endpoint; do not infer its
maximum SDP size from `/max-size`. Apply your own transfer/buffer limits and account
for runtime, proxy, and WebRTC message limits.

Current clients measure local limits against original content bytes, not legacy
Base64/JSON or CCB1 container sizes. They advertise receive limits using STOMP
CONNECT headers in P2S and data-channel capability controls in P2P. Legacy peers
may still enforce the serialized `combinedRawPayloadSizeInBytes` value and reject
content below the new original-content limit because of encoding overhead. Preserve
that legacy size field's representation-specific meaning for interoperability.

Client-relevant server settings (defaults from this tree):

| Environment variable | Default | Effect |
| --- | --- | --- |
| `CC_PORT` | `8080` | HTTP listening port |
| `CC_P2P_ENABLED` | `false` | Selects P2P instead of P2S |
| `CC_ALLOWED_ORIGINS` | `*` | WebSocket allowed origin value; not HTTP CORS |
| `CC_MAX_MESSAGE_SIZE_IN_MiB` | `1` | Base message size when byte override is not positive; nonpositive MiB falls back to 1 |
| `CC_MAX_MESSAGE_SIZE_IN_BYTES` | `0` | Positive value overrides MiB setting |
| `CC_P2P_STUN_URL` | `stun:stun.l.google.com:19302` | P2P ICE discovery URL, also for the Share page |
| `CC_MAX_WS_GLOBAL_CONNECTIONS` | `-1` | P2P global connection cap, and apart from it the cap for `/filesharing` in both modes; `-1` unlimited |
| `CC_MAX_WS_CONNECTIONS_PER_USER` | `-1` | P2P per-user connection cap, and apart from it the cap for `/filesharing` in both modes; `-1` unlimited |
| `CC_FILE_RELAY_LIMIT_MiB` | `100` | Largest file transfer passed on by the server, both modes; `0` off, `-1` unlimited |
| `CC_SHARE_ENABLED` | `false` | Public [Share page](#sharing-with-someone-without-an-account), both modes; browsers need HTTPS for it |
| `CC_SHARE_GUEST_RELAY_MiB` | `0` | How much the server passes on for two guests of the Share page; `0` nothing, `-1` unlimited |
| `CC_FILE_RELAY_DAILY_MiB` | `2048` | How much the server passes on for one account in a day, both modes; `0` nothing, `-1` unlimited |
| `CC_RELAY_MONTHLY_GiB` | `0` | The same for the whole server in a month; `0` unlimited |
| `CC_HELD_FILES_ACCOUNT_MiB` | `2048` | How much the server keeps for one account, [for devices that are off](#files-for-a-device-that-is-off); `0` off |
| `CC_HELD_FILES_TOTAL_GiB` | `20` | The same for everybody together. 1 GiB or 5 % of the disk always stay free |
| `CC_HELD_FILES_DIR` | `./held-files` | Where they lie. Not for backups, and not for two servers |
| `CC_LINKS_ENABLED` | `false` | [Links](#links-for-people-without-an-account) to download files and to send some, for people without an account; browsers need HTTPS for them |
| `CC_TIME_ZONE` | empty | Where these days and months begin, like `Asia/Ho_Chi_Minh`; empty is the time zone of the server |
| `CC_P2P_SIGNALING_RATE_LIMIT_PER_SEC` | `-1` | P2P token bucket; nonpositive disables |
| `CC_SESSION_TIMEOUT` | `525960m` | HTTP session inactivity timeout |
| `CC_SESSION_PERSISTENCE_ENABLED` | `true` | JDBC sessions that survive a restart, H2/PostgreSQL |
| `CC_SIGNUP_ENABLED` | `false` | Public registration and captcha |
| `CC_CAPTCHA_DIFFICULTY_PERCENT` | `100` | Captcha presentation difficulty, clamped to 0–100 |
| `CC_MAX_USER_ACCOUNTS` | `-1` | Regular user account cap, excluding the administrator. `-1` is unlimited. |
| `CC_ACCOUNT_PURGE_TIMEOUT_SECONDS` | `-1` | Inactive non-admin cleanup at startup; negative disables |
| `CC_MAX_UNIQUE_IP_ATTEMPTS` | `15` | Brute-force tracker unique-IP threshold |
| `CC_MAX_ATTEMPTS_PER_IP` | `30` | Brute-force tracker per-IP threshold |
| `CC_TRUSTED_PROXIES` | empty | Whose `X-Forwarded-For` counts, see [Where a request comes from](#where-a-request-comes-from) |
| `CC_LOCK_TIMEOUT_SECONDS` | `60` | Brute-force lockout base duration |
| `CC_LOCK_TIMEOUT_SCALING_FACTOR` | `2` | Per-IP lock duration scaling |
| `CC_EXTERNAL_BROKER_ENABLED` | `false` | P2S external STOMP broker relay |
| `CC_BROKER_HOST` / `CC_BROKER_PORT` | `localhost` / `61613` | Backend broker connection; clients still use `/clipsocket` |
| `CC_BROKER_USERNAME` / `CC_BROKER_PASSWORD` | `admin` / `admin` | Server-to-broker credentials, not client HTTP credentials |
| `CC_UPDATE_CHECK_ENABLED` | `true` | Asks once a day whether a newer version is out, for the administrator to see |
| `CC_DISCOVERY_ENABLED` | `false` | Apps in the same home network [find this server](#finding-a-server-at-home); not for a server on the Internet |
| `CC_DISCOVERY_PORT` | `8765` | UDP port for that; the apps ask only at 8765 |
| `CC_SERVER_KEY_FILE` | `database/server_key.pem` | The key by which the apps know this server again |
| `CC_DONATIONS_ENABLED` | `false` | Donation link behavior |

Database, logging, and BFA cache settings are operator settings documented in the
[server configuration guide](../README.md#-server-configuration) and
[application properties](ClipCascade_Backend/src/main/resources/application.properties).
Clients cannot change server configuration through an API endpoint. Treat settings
as deployment-specific; most are not exposed by the small discovery API.

Brute-force failures/disabled accounts normally reach the same login error flow;
there is no client-facing structured lockout duration or `Retry-After` contract.
Stop automatic bad-credential retries and let the user resolve credentials or
ask an admin to inspect/unlock the account.

## Recovery and troubleshooting

Reconnect with backoff and jitter. Revalidate the HTTP session after transport
failure or sleep. If authenticated, rediscover mode/limits as needed and recreate
the socket; if unauthenticated, obtain a new login CSRF token, authenticate, and
replace cookies and the authenticated CSRF token. Never keep reconnecting with a
known-revoked cookie. Deliberate logout must disable automatic reconnection.

| Symptom | Checks / action |
| --- | --- |
| A JSON endpoint returns HTML or a redirect | Disable automatic redirects during diagnosis; check `/whoami`, cookie scope, and session expiry. A followed `200` login page is not success. |
| Login redirects to `?error` | Check exact username, lowercase SHA3-512 of original UTF-8 password, enabled status, and lockout. Do not double-hash the digest. |
| Mutation returns `403` | Fetch a fresh CSRF token for the same session and use its named header; admin session-logout routes also return `403` for non-admins. |
| Admin route returns `400 Forbidden` | Verify `/whoami` reports `ADMIN`; most controller checks use `400`, not `403`. |
| WebSocket upgrade fails | Confirm mode/path, cookie, origin, proxy Upgrade support, TLS trust, and authentication. A public `/health` success does not establish a valid login. |
| STOMP connects but receives nothing | Wait for CONNECTED; subscribe to `/user/queue/cliptext`; send to `/app/cliptext`; compare usernames and check encoding settings. |
| P2S disconnects only on large clipboard updates | Measure serialized UTF-8 frame size, Base64/GCM overhead, broker/proxy limits, and `/max-size`. |
| P2P peer list appears but channel never opens | Check initiator ordering, SDP/candidate exchange, candidate timing, STUN/network reachability, and NAT constraints. Signaling presence is not channel readiness. |
| P2P negotiation intermittently stalls | Check signaling rate-limit drops, stale peer IDs, and conflicting recovery offers. |
| P2P disconnects after idle time | Respond to WebSocket ping with pong; data-channel traffic cannot satisfy signaling heartbeat checks. |
| Decryption/JSON errors | Align encryption enabled, original password, username, extra salt, and iterations; check Base64 fields and ciphertext/tag splitting. |
| Partial files or transfers never finish | Enforce ordered UTF-8-safe fragmentation, same metadata per transfer, complete reassembly before decrypt, and avoid interleaved transfers. |
| Clipboard repeats indefinitely | Suppress local events from received content and the sender's P2S echo, using plaintext comparisons. |
| Renamed/deleted username cannot be registered again | User-info records can reserve a name until startup purges records marked for deletion. |

No catch-up endpoint exists. A reconnect can miss updates while offline; choose
an explicit local policy for whether to send the current clipboard after reconnect
instead of assuming the server holds the latest value.

## Interoperability acceptance checklist

Use two sessions on the same account, plus a separate account to check routing.
Run against both server modes and, where relevant, against desktop and mobile.
These are implementation acceptance checks, not claims of automated test coverage.

- [ ] Login succeeds with a digest and fails with an incorrect credential; JSON
      checks detect redirects/HTML and CSRF tokens are refreshed after re-login.
- [ ] Signup retains its captcha session, handles consumed challenges, and logs
      in separately after successful registration.
- [ ] Same-account sessions exchange text; separate accounts do not receive the
      application's user-targeted clipboard messages.
- [ ] Unicode, emoji, multiline text, and quotes survive JSON and STOMP byte counts.
- [ ] Encryption round-trips with official clients, including matching nondefault
      salt/iterations; mismatched settings and altered tags fail without pasting.
- [ ] PNG images and multiple files decode correctly; filenames and file contents
      survive legacy JSON/Base64 and CCB1, including empty files and duplicate names.
- [ ] Leading `U+FEFF`, Unicode, line breaks, and empty binary text survive unchanged.
- [ ] Old clients/servers use legacy fallback; mixed recipient groups receive one
      representation each; binary/control messages never reach unopted-in clients.
- [ ] Recipient snapshots reset on reconnect, expire correctly, and fall back safely
      when discovery is unsupported or lists are invalid/oversized.
- [ ] Advertised receive limits filter peers independently; missing size metadata
      does not bypass the receiver's actual-content size check.
- [ ] P2S echo does not cause clipboard loops; reconnection resubscribes.
- [ ] P2P initiator ordering works with either peer joining first; peer departure,
      sleep/resume, and fresh IDs remove stale connections.
- [ ] P2P payloads below/above 15360 bytes and multibyte characters at chunk
      boundaries reassemble; keepalive messages never modify the clipboard.
- [ ] Incomplete/invalid fragments are bounded and discarded; local size limits
      work even when sender metadata understates the actual size.
- [ ] Near-limit P2S data and excess P2P connections/rate limits fail gracefully.
- [ ] Password/status/name changes and admin logout revoke sessions; clients close
      direct channels and do not automatically reconnect using stale credentials.
- [ ] Restart is handled with both in-memory and persistent sessions; a live HTTP
      session never leads the client to reuse a dead socket or old subscription.

## Implementation sources

When changing the protocol, update this guide alongside these sources:

- [HTTP routes and STOMP message handler](ClipCascade_Backend/src/main/java/com/acme/clipcascade/controller/ClipCascadeController.java)
- [Authentication and access rules](ClipCascade_Backend/src/main/java/com/acme/clipcascade/config/SecurityConfiguration.java)
- [Session persistence and cookies](ClipCascade_Backend/src/main/java/com/acme/clipcascade/config/SessionPersistenceConfiguration.java)
- [Device links](ClipCascade_Backend/src/main/java/com/acme/clipcascade/controller/DeviceLinkController.java)
- [Session revocation](ClipCascade_Backend/src/main/java/com/acme/clipcascade/service/SessionService.java)
- [Live socket revocation](ClipCascade_Backend/src/main/java/com/acme/clipcascade/service/LiveWebSocketService.java)
- [User validation](ClipCascade_Backend/src/main/java/com/acme/clipcascade/utils/UserValidator.java)
- [Pagination](ClipCascade_Backend/src/main/java/com/acme/clipcascade/utils/PagingUtility.java)
- [STOMP configuration](ClipCascade_Backend/src/main/java/com/acme/clipcascade/config/StompWebSocketConfig.java)
- [Binary relay endpoint and validation](ClipCascade_Backend/src/main/java/com/acme/clipcascade/controller/BinaryClipboardController.java)
- [P2S capabilities, recipient snapshots, and delivery](ClipCascade_Backend/src/main/java/com/acme/clipcascade/service/P2SDeliveryService.java)
- [File sharing handler](ClipCascade_Backend/src/main/java/com/acme/clipcascade/config/FileShareWebSocketHandler.java)
- [Files for a device that is off](ClipCascade_Backend/src/main/java/com/acme/clipcascade/service/HeldFiles.java)
- [Links for people without an account](ClipCascade_Backend/src/main/java/com/acme/clipcascade/service/HeldLinks.java)
- [P2P signaling handler](ClipCascade_Backend/src/main/java/com/acme/clipcascade/config/P2PWebSocketHandler.java)
- [Configuration and size calculations](ClipCascade_Backend/src/main/java/com/acme/clipcascade/config/ClipCascadeProperties.java)
- [Official desktop HTTP client](../ClipCascade_Desktop/src/utils/request_manager.py)
- [Desktop credential preparation](../ClipCascade_Desktop/src/core/application.py)
- [Desktop STOMP client](../ClipCascade_Desktop/src/stomp_ws/stomp_manager.py)
- [Desktop P2P and fragmentation](../ClipCascade_Desktop/src/p2p/p2p_manager.py)
- [Desktop encryption](../ClipCascade_Desktop/src/utils/cipher_manager.py)
- [Desktop CCB1 codec](../ClipCascade_Desktop/src/utils/binary_protocol.py)
- [Desktop recipient snapshot cache](../ClipCascade_Desktop/src/utils/relay_recipients.py)
- [Desktop image/file serialization](../ClipCascade_Desktop/src/clipboard/clipboard_manager.py)
- [Desktop configuration defaults](../ClipCascade_Desktop/src/core/config.py)
- [Mobile key derivation](../ClipCascade_Mobile/src/App.js)
- [Mobile encryption, WebRTC, and fragmentation](../ClipCascade_Mobile/src/StartForegroundService.js)
- [Mobile CCB1 codec](../ClipCascade_Mobile/src/BinaryProtocol.js)
- [Browser CCB1 codec](ClipCascade_Backend/src/main/resources/static/assets/js/binary-protocol.js)
