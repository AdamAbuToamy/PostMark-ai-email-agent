# ADR: one central session with a protected application backend

Status: implemented; actual home-server rollout requires accepted SSH access or
operator execution. Primary origin requested: `http://adamserver`.

```mermaid
flowchart LR
  C[Phone / computer with Tailscale] -->|MagicDNS HTTP port 80| T[Tailscale Serve]
  T -->|loopback port 9080| N[Nginx gateway]
  N -->|session verification on every app request| D[Django auth / server sessions]
  D --- S[(Persistent portal SQLite: Argon2 hashes and sessions)]
  N -->|only after authorization: private machine credential| E[Email Agent private port 8000]
  E --- M[(Existing mail/token/runtime bind mounts)]
```

Use Django's established Argon2 password and database-session implementation
rather than a new cookie/JWT authentication scheme. Nginx `auth_request` protects
all app paths before forwarding. Logout deletes the current server-side session;
password change invalidates existing sessions. No auth subrequest is cached.
The login endpoint is rate limited. User password values exist transiently for
verification but are never persisted as cleartext or placed in logs/arguments.

Keep Email Agent's authorization and Origin/approval checks intact. Its existing
secret becomes an automatically generated machine credential, never the portal
user's chosen password. The gateway strips client Authorization/Cookie/forwarding
headers and injects the machine credential only after central authorization and
original-method/Origin validation. The gateway cannot turn a general AI request
into an approved Gmail action; the existing account-bound approval handler and
adapter boundary remain authoritative.

Application ports are unpublished; auth is unpublished; only the gateway is
published on loopback. The proxy has no Docker socket. A default Compose override
retains the prefix/private networking on routine application updates. No existing
mail database or token path is moved. Prefixing is a frontend transport/routing
concern and does not change model prompts, classification policy or quality.

Path-based applications share one browser origin and must be trusted server
applications. Untrusted email content retains the existing isolated rendering.
Future apps require explicit protected-route, compatibility and logout tests;
they are not auto-enrolled from arbitrary containers.

HTTP is an explicit user requirement. Secure-only browser cookies and HTTPS PWA
features are unavailable on this origin; cookies remain host-only/HttpOnly/
SameSite Strict with exact Origin checks. Tailscale encrypts the private network
leg and no arbitrary LAN/public HTTP listener is opened. HTTPS remains possible
as a separately configured exact origin, without buying a domain, but it is not
silently substituted for the requested short HTTP name.

Tests distinguish private Compose/browser fixtures, client MagicDNS resolution,
actual host rollout, and physical host reboot. None implies the others.
