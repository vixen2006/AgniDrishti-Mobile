# Security notes — AgniDrishti dashboard

AgniDrishti is a read-mostly analytical dashboard over **public satellite data**
(NASA FIRMS) and **open facility registries**. It is intended to sit inside a
public-sector network (NTRO / SPCB / CAQM analysts) or behind a reverse proxy.
This note records the threat model and the controls that ship in the code.

## What the system holds

| Data | Sensitivity | Notes |
|---|---|---|
| Thermal-source registry, model, explanations, anomalies | public-derived | rebuildable from free data; no personal data |
| Live detections, alerts (`alerts.json`, `alerts.db`) | public-derived + analyst triage notes | free-text triage notes are the only operator-authored content |
| `.env` (`FIRMS_MAP_KEY`, `CDSE_USERNAME/PASSWORD`, optional `AGNI_WRITE_TOKEN`) | **secret** | never committed (`.gitignore`), never baked into the image (`.dockerignore`), never returned by any endpoint |

No PII is collected or stored. The only identity-like field is the optional
`by` string an analyst attaches to a status change (capped at 120 chars).

## Threat model

* **Reader on the network / internet** — can read everything served; that is by
  design (public-derived data). Must not be able to alter triage state, exhaust
  upstream FIRMS quotas, or use the dashboard as an injection vector.
* **Malicious client input** — path/query parameters, JSON bodies, and stored
  triage notes rendered in evidence packs / reports.
* **Secret leakage** — API keys showing up in logs, error messages, or JSON.
* **Abuse of write endpoints** — spamming `POST /api/refresh` (which hits NASA
  FIRMS) or the status endpoint.

Out of scope for the prototype: authentication of *readers*, TLS termination
(do it at the proxy), multi-tenant isolation, audit-log tamper evidence.

## Controls in the code

### Read-only surface
Every `GET` is served from in-memory state loaded at startup; nothing a reader
sends reaches a shell, a file path, or a SQL string. The only file-serving
routes are `StaticFiles` mounts (`/` and `/chips`), which reject traversal.

### Write endpoints are gated
| Endpoint | Control |
|---|---|
| `POST /api/refresh` | global token bucket, **1 per 60 s**, `429` + `Retry-After`; the hourly poller bypasses HTTP entirely |
| `POST /api/alerts2/{key}/status` | per-client-IP token bucket, **30 per minute**, `429` + `Retry-After`; optional **`X-Agni-Token`** (see below); status must be one of four values; note capped at 2000 chars, `by` at 120; body must be a JSON object |

Set `AGNI_WRITE_TOKEN` (environment variable, or a line in `.env`) to require
`X-Agni-Token: <token>` on status changes; a missing or wrong token is `401`.
When unset the endpoint is open (demo mode) and the server prints one line at
startup saying so. Comparison is constant-time (`hmac.compare_digest`). The
token value is never logged and is redacted from error messages.

### Strict path parameters
* alert keys must match `^a_-?\d+\.\d{3}_-?\d+\.\d{3}x{0,4}$` (the pipeline's own
  key format plus its collision suffix) — anything else is `404` before any lookup;
* state names must match `^[A-Za-z &'.-]{2,60}$` — same treatment;
* source ids are typed `int` by FastAPI (`422` otherwise);
* trailing-window parameters are capped server-side: `days<=3650`,
  `months<=120`, `weeks<=52`, `min_z>=0`.

### Output encoding
Evidence packs and state reports are server-rendered HTML with **no JavaScript**;
every interpolated value goes through `html.escape`. KML output escapes with
`xml.sax.saxutils.escape`. Test coverage: `tests/test_api_contracts.py`
asserts no `<script` in evidence packs and that no `.env` value appears in any
response body.

### Response headers (all routes, static included)
```
X-Content-Type-Options: nosniff
X-Frame-Options: SAMEORIGIN
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: geolocation=()
```
A Content-Security-Policy is not set yet because the dashboard loads MapLibre,
fonts and basemap tiles from third-party CDNs; add one at the proxy once the
allow-list is fixed.

### Secrets handling
* `.env` is read by `server.core.load_env` / `pipeline.feeds`; values are used
  only to build upstream requests. `pipeline.feeds` replaces the MAP_KEY with
  `<MAP_KEY>` in any message it prints; `server.security.redact` strips every
  `.env` value from the `502` detail of a failed refresh.
* `live_meta.feeds` (served in state reports) carries only status words
  (`map_key_api`, `keyless_csv`, `cached`).

## Deployment guidance
* Terminate TLS and (if readers must be authenticated) SSO at a reverse proxy;
  run uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy>` so the
  per-IP limiter sees client addresses, not the proxy's.
* Run the container as-is (non-root uid 10001) with `./data` writable by it.
* Keep `data/processed/alerts.db` on persistent storage; it is the only state
  that cannot be regenerated from public data.

## Rotating keys
1. Get a new key: FIRMS MAP_KEY at <https://firms.modaps.eosdis.nasa.gov/api/map_key/>,
   Copernicus Data Space credentials at <https://dataspace.copernicus.eu/>,
   a fresh `AGNI_WRITE_TOKEN` with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. Update `.env` (or the container's environment) and restart the server —
   values are read once at startup / per pipeline run.
3. Revoke the old key upstream. Nothing in the repository or the image needs to
   change; `git log -p -- .env` should always be empty.

## Reporting
Report issues to the team lead privately (see `TEAM_SETUP.md`); do not open a
public issue with a working exploit.
