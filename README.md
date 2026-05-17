# 3D Filament Inventory Management

Internal filament inventory system with a Flask API, a Streamlit dashboard, session-based user access, API-key-based automation, approval workflow, and full-state backup/restore.

This README documents the system as it is implemented now. It does not describe planned or aspirational behavior.

## Overview

How it works:

- Users log in with username/password and a Flask session cookie.
- Session-authenticated writes require a CSRF token.
- API clients do not log in. They use `X-API-Key` for print-usage endpoints.
- Admin endpoints use a separate `X-Admin-API-Key` and are also protected by admin IP allowlisting and lockout rules.
- Sensitive inventory changes can go through an approval workflow.
- Backups now cover full operational state, not just filament inventory.
- Startup now fails fast on several invalid security and configuration states.

## Key Files And Directories

- `app.py`: Flask API, auth, approval workflow, admin endpoints, startup validation.
- `dashboard.py`: Streamlit UI for login, inventory work, admin review, and user management.
- `backup_manager.py`: Backup creation, listing, restore, integrity verification.
- `storage.py`: Filament storage.
- `workflow_storage.py`: User and approval-request storage.
- `data/filaments.json`: Inventory records.
- `data/users.json`: User accounts.
- `data/change_requests.json`: Approval requests.
- `data/api_key.txt`: Standard API key.
- `data/admin_api_key.txt`: Admin API key.
- `data/session_secret.txt`: Flask session signing secret.
- `data/idempotency_cache.json`: Persistent idempotency replay cache.
- `backups/`: ZIP snapshots created by the admin backup endpoint.

## Environment And Local Setup

Requirements:

- Python 3.10 or newer.
- PowerShell examples below assume you are running from the project root.
- `waitress` is required for the standard non-dev API path.
- If you move this project to another PC, do not reuse a copied `.venv`.

## Move To Another PC

### Transfer for runtime-only use

Transfer these files and folders:

- top-level Python runtime files: `app.py`, `dashboard.py`, `serve_api.py`, `runtime_defaults.py`, `startup_validation.py`, `idempotency_support.py`, `maintenance_state.py`, `storage.py`, `workflow_storage.py`, `backup_manager.py`, `logging_setup.py`, `admin_audit.py`, `models.py`, `host_status.py`
- runtime batch files: `setup_host_environment.bat`, `start_host_services.bat`, `stop_host_services.bat`, `check_host_services.bat`
- optional proxy files for friendly LAN URLs: `Caddyfile`, `start_proxy.bat`, `stop_proxy.bat`, `check_proxy.bat`, `LAN_ACCESS_GUIDE.md`
- runtime requirements: `requirements.txt`
- state to keep: `data/`
- backup history if you want it preserved: `backups/`

### Transfer for full dev/test use

Transfer everything needed for runtime, plus:

- `tests/`
- `tools/`
- `requirements-dev.txt`
- `pytest.ini`
- `pyrightconfig.json`
- `.vscode/` if you want the same local editor tasks and launch configs

### Do not transfer

Do not copy these generated local files and folders to the new PC:

- `.venv/`
- `__pycache__/`
- `.pytest_cache/`
- `.ruff_cache/`
- `logs/`
- `baseline_snapshots/`

### First-time setup on a new PC

1. Copy the required files and folders to the new machine.
2. Open PowerShell in the project root.
3. Run the setup script:

```powershell
.\setup_host_environment.bat
```

4. If this machine will also run tests and audit tools, install the dev extras:

```powershell
.\setup_host_environment.bat --dev
```

What the setup script does:

- creates a new `.venv`
- upgrades `pip`
- installs `requirements.txt`
- optionally installs `requirements-dev.txt`
- creates `data/`, `logs/`, and `backups/` if they are missing
- creates `baseline_snapshots/` when `--dev` is used

### Start after setup

After setup finishes, use the normal launcher flow:

```powershell
start_host_services.bat
check_host_services.bat
```

Install runtime dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Install dev and verification tools:

```powershell
python -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` adds:

- `pytest`
- `ruff`
- `bandit`
- `pip-audit`

Optional runtime tuning for non-dev API serving:

- `WAITRESS_THREADS`: worker thread count for Waitress. Default: `8`.
- `FILAMENT_API_HOST`: optional Windows launcher override for API bind host. Default: `127.0.0.1`.
- `FILAMENT_DASHBOARD_HOST`: optional Windows launcher override for dashboard bind host. Default: `0.0.0.0`.

For reverse-proxy mode with Caddy, set `FILAMENT_DASHBOARD_HOST=127.0.0.1` before `start_host_services.bat` so only Caddy exposes the dashboard to the LAN.

## Starting The System

Serving model:

- Development or test runs use Flask's built-in server.
- Non-dev API runs use `serve_api.py`, which applies runtime settings first and then serves with Waitress.

The runtime selection still happens inside `app.py` based on `APP_ENV` and `FLASK_DEBUG`, but the main non-dev entrypoint is `serve_api.py`.

### Option 1: Windows launcher

Run:

```powershell
setup_host_environment.bat
start_host_services.bat
```

This starts:

- Waitress-served API on port `54837` with `APP_ENV=production`
- Streamlit dashboard on port `54838`
- API bound to `127.0.0.1` by default
- Dashboard bound to `0.0.0.0` by default so other devices on the LAN can open it

For the optional reverse-proxy path, keep the API on `127.0.0.1` and start the dashboard on `127.0.0.1` as well:

```powershell
$env:FILAMENT_API_HOST = "127.0.0.1"
$env:FILAMENT_DASHBOARD_HOST = "127.0.0.1"
start_host_services.bat
start_proxy.bat
```

That keeps both Python services local-only and exposes only Caddy on port `80`.

To stop services started by the launcher:

```powershell
stop_host_services.bat
```

`stop_host_services.bat` only stops the API and dashboard windows started by `start_host_services.bat`. It does not stop unrelated manual `serve_api.py`, `app.py`, or Streamlit processes.

`stop_host_services.bat` now targets this project's standard host API/dashboard processes on ports `54837` and `54838`. It does not stop unrelated manual `app.py` dev-server runs or other Python/Streamlit processes on different ports.

To check launcher window presence and local URL reachability:

```powershell
check_host_services.bat
```

This checks the API/dashboard windows plus:

- API health: `http://127.0.0.1:54837/`
- Dashboard root: `http://127.0.0.1:54838`

When Windows does not expose a titled console window for one of the services, `check_host_services.bat` falls back to process/port detection for this project.

If startup looks incomplete, run `check_host_services.bat` first, then review `logs/startup.log` and the corresponding launcher window.

Optional launcher overrides:

```powershell
$env:FILAMENT_API_HOST = "127.0.0.1"
$env:FILAMENT_DASHBOARD_HOST = "0.0.0.0"
start_host_services.bat
```

If you change the API bind host to a non-loopback address, non-dev startup requires session-cookie settings appropriate for that exposure. At minimum, `SESSION_COOKIE_SECURE=true` is required.

### Option 1b: Caddy reverse proxy for a friendly LAN URL

This repository now includes an optional Windows Caddy setup for a friendly LAN URL such as `http://filamentdashboard`.

What it does:

- listens on port `80` with Caddy
- reverse-proxies to `127.0.0.1:54838`
- keeps the Flask API on `127.0.0.1:54837`
- avoids direct LAN access to the API port for normal dashboard use

Important notes:

- Caddy is not bundled in this repository.
- Put `caddy.exe` on `PATH`, in `./caddy/caddy.exe`, or in `./caddy.exe`.
- On Windows, the simplest install is:

```powershell
winget install --id CaddyServer.Caddy --accept-source-agreements --accept-package-agreements --silent
```

- The proxy scripts also detect the standard WinGet install location automatically.
- Root-path proxying is used, so no Streamlit `baseUrlPath` change is required.
- Caddy handles WebSocket upgrades for Streamlit automatically.

Host-PC commands:

```powershell
$env:FILAMENT_API_HOST = "127.0.0.1"
$env:FILAMENT_DASHBOARD_HOST = "127.0.0.1"
start_host_services.bat
start_proxy.bat
check_proxy.bat
```

Local test URLs:

- `http://127.0.0.1:54838` for the direct dashboard
- `http://127.0.0.1` for the proxied dashboard

Intended LAN URL after DNS or hosts-file mapping:

- `http://filamentdashboard`

Firewall guidance:

- for direct dashboard mode, allow inbound `54838/TCP` on `Private`
- for Caddy mode, allow inbound `80/TCP` on `Private`
- keep `54837/TCP` local-only unless you intentionally design direct LAN API access

Suggested firewall command for the proxy listener:

```powershell
netsh advfirewall firewall add rule name="Filament Dashboard Caddy HTTP" dir=in action=allow protocol=TCP localport=80 profile=private
```

To remove that rule later:

```powershell
netsh advfirewall firewall delete rule name="Filament Dashboard Caddy HTTP"
```

See `LAN_ACCESS_GUIDE.md` for router DNS, hosts-file mapping, and Windows computer-name guidance.

### Option 2: Manual start

API, development:

```powershell
$env:APP_ENV = "development"
$env:PORT = "54837"
$env:HOST = "127.0.0.1"
.\.venv\Scripts\python.exe app.py
```

API, non-dev path:

```powershell
$env:APP_ENV = "production"
.\.venv\Scripts\python.exe serve_api.py --host 127.0.0.1 --port 54837
```

In the non-dev path, `serve_api.py` applies runtime settings first and then `app.py` serves the Flask app with Waitress instead of Flask's built-in server.

API, non-dev path with explicit Waitress tuning:

```powershell
$env:APP_ENV = "production"
.\.venv\Scripts\python.exe serve_api.py --host 127.0.0.1 --port 54837 --waitress-threads 12
```

Dashboard:

```powershell
.\.venv\Scripts\python.exe -m streamlit run dashboard.py --server.address 127.0.0.1 --server.port 54838
```

Manual reverse-proxy mode example:

```powershell
.\.venv\Scripts\python.exe -m streamlit run dashboard.py --server.address 127.0.0.1 --server.port 54838
caddy run --config .\Caddyfile --adapter caddyfile
```

If you start the API or dashboard manually, stop them in the terminal where they were launched. `stop_host_services.bat` is only for the Windows launcher flow.

Recommended local URLs:

- API: `http://127.0.0.1:54837`
- Dashboard: `http://127.0.0.1:54838`
- API health endpoint: `http://127.0.0.1:54837/`

### Windows Run Steps

Use this Windows launcher flow for the standard local setup.

1. Start services:

```powershell
setup_host_environment.bat
start_host_services.bat
```

2. Verify status:

```powershell
check_host_services.bat
```

Expected checks:

- API launcher detected
- Dashboard launcher detected
- API health reachable at `http://127.0.0.1:54837/`
- Dashboard reachable at `http://127.0.0.1:54838`

3. Stop services:

```powershell
stop_host_services.bat
```

4. Troubleshoot when verification fails:

- read `logs/startup.log` for startup and setup events
- read `logs/api.log` for API runtime errors
- read `logs/admin_audit.log` for admin audit events when relevant
- read `logs/shutdown.log` for shutdown events from the launcher
- check the API or dashboard launcher window for the immediate failure output

Interpretation notes:

- If `check_host_services.bat` says the URLs are reachable but launcher detection fails, the listener on that port may be a manual run or a stale process from the same project.
- If launcher detection succeeds but the URLs are unreachable, startup likely failed inside one or both service processes.
- `stop_host_services.bat` targets the standard host API/dashboard processes on ports `54837` and `54838`. Manual runs on different ports must still be stopped manually.

## Startup And Bootstrap Behavior

### Files created automatically

On startup, the app ensures these files exist:

- `data/filaments.json`
- `data/users.json`
- `data/change_requests.json`

If missing, these secrets and keys are generated automatically:

- `data/session_secret.txt`
- `data/api_key.txt`
- `data/admin_api_key.txt`

The idempotency cache file is created when replay state is first persisted.

### Dev vs non-dev mode

Environment mode is controlled by `APP_ENV`.

- Dev/test mode: `APP_ENV=dev`, `development`, or `test`, or `FLASK_DEBUG=true`
- Non-dev mode: anything else, including the default `APP_ENV=production`

Default bootstrap usernames:

- Admin: `admin`
- Standard user: `operator`

Default bootstrap passwords only exist in dev/test mode:

- Admin: `admin123`
- Standard user: `operator123`

### Non-dev bootstrap restrictions

In non-dev mode, the app will not seed missing default users unless you explicitly provide safe bootstrap passwords.

If `data/users.json` does not already contain at least one admin and one non-admin user, you must set:

- `DEFAULT_ADMIN_PASSWORD`
- `DEFAULT_USER_PASSWORD`

In non-dev mode, those passwords:

- cannot be blank
- cannot use the built-in dev defaults

Practical first-start example for non-dev:

```powershell
$env:APP_ENV = "production"
$env:DEFAULT_ADMIN_PASSWORD = "replace-this-admin-password"
$env:DEFAULT_USER_PASSWORD = "replace-this-operator-password"
$env:SESSION_COOKIE_SECURE = "true"
$env:HOST = "127.0.0.1"
.\.venv\Scripts\python.exe serve_api.py --host 127.0.0.1 --port 54837
```

If valid users already exist in `data/users.json`, the app does not need bootstrap passwords to start.

### Persisted key and secret behavior

The app treats these as critical persisted state:

- `data/session_secret.txt`
- `data/api_key.txt`
- `data/admin_api_key.txt`

Behavior:

- Missing file: generate a fresh secure value automatically.
- Existing file with blank content: startup fails.
- Existing file with suspiciously short content: startup fails.

The app no longer silently accepts empty or obviously weak persisted secret material.

### User-store validation rules

Startup now fails if active users are structurally invalid.

Required for each active user:

- `id`
- `username`
- `passwordHash`
- valid `role` of `admin` or `user`

Required at startup overall:

- at least one active admin user
- at least one active non-admin user

If `data/users.json` is malformed JSON or has the wrong shape, startup fails.

### Session cookie validation rules

Session cookies are always `HttpOnly`.

The app validates:

- `SESSION_COOKIE_SAMESITE` must be `Lax`, `Strict`, or `None`
- if `SESSION_COOKIE_SAMESITE=None`, then `SESSION_COOKIE_SECURE=true`
- outside dev/test, if `HOST` is not loopback, then `SESSION_COOKIE_SECURE=true`

This means a non-dev deployment bound to a non-loopback host must use secure cookies.

### Admin allowlist validation rules

`ADMIN_ALLOWED_IPS` is parsed as a comma-separated allowlist.

Supported entries:

- individual IPs
- CIDR ranges
- `localhost`
- `*`

If any configured entry is invalid, startup fails.

Default:

```text
127.0.0.1,::1
```

If you set `TRUST_PROXY=true`, admin IP checks use the first value in `X-Forwarded-For`. Only enable that behind a trusted reverse proxy.

## Session Access vs API-Key Access

Use the auth model that matches the caller.

| Caller | Auth mechanism | Typical use |
|---|---|---|
| User in dashboard/browser | Session cookie + `X-CSRF-Token` for writes | Inventory work, approvals, user management |
| API client or print reporter | `X-API-Key` | `use` and `bulk-use` print consumption updates |
| Admin automation | `X-Admin-API-Key` | Backup, restore, key rotation, maintenance, audit |

Key differences:

- The dashboard does not use `X-API-Key` for normal user actions.
- API clients cannot use session login.
- Standard API key access does not grant admin endpoint access.
- Admin endpoints do not accept `X-API-Key`.
- In the recommended LAN deployment, the Flask API stays loopback-only and the dashboard is the only LAN-facing service.

## Login And Session Auth

### High-level flow

1. User submits username/password to `POST /api/auth/login`.
2. If valid, Flask sets the session cookie.
3. The API response also returns `csrfToken`.
4. The dashboard stores that CSRF token and sends it as `X-CSRF-Token` on session-authenticated writes.
5. `GET /api/auth/me` returns the current session user and CSRF token if the session is still valid.
6. `POST /api/auth/logout` clears the session.

Dashboard access notes:

- The Streamlit dashboard now requires login before it shows live inventory data or workflow controls.
- The dashboard talks to the Flask API from the host itself using a server-side `requests.Session` per Streamlit session.
- That means LAN laptops only need the dashboard URL. They do not need direct browser access to the Flask API.
- Because the browser is talking to Streamlit rather than Flask directly, opening the dashboard by host name or by IP does not change Flask cookie handling.

### What requires CSRF

Any mutating API request made under session auth requires `X-CSRF-Token`.

Examples:

- creating filaments
- updating filaments through the dashboard
- submitting approval requests
- approving or rejecting requests
- creating users
- activating or deactivating users
- resetting passwords
- logout

Requests authenticated with `X-API-Key` or `X-Admin-API-Key` do not use CSRF.

### Default credential warning

User API responses include `usingDefaultCredentials` for the default bootstrap usernames. The dashboard shows this as a warning so operators know those seeded credentials should be replaced.

## Roles And Access Rules

Supported roles:

- `user`
- `admin`

Role behavior:

- Unauthenticated visitors see the dashboard login screen instead of live inventory data.
- Any authenticated user can log in and use standard dashboard workflows.
- Only admins can access admin-session routes such as user management and approval review.
- Only admins can directly delete filaments, archive filaments, auto-archive empty spools, and manage user accounts.
- Standard users can add filaments and edit non-sensitive fields directly.
- Standard users cannot directly change `remainingWeight` through the normal update endpoint; that requires admin approval unless the caller is already an admin.

## Common Operator Tasks

### 1. First startup in dev/test

If you are running locally for development or testing, the app will seed:

- admin / `admin123`
- operator / `operator123`

Those defaults are for dev/test only.

### 2. First startup in non-dev

If you do not already have a valid `data/users.json`, set bootstrap passwords first:

```powershell
$env:APP_ENV = "production"
$env:DEFAULT_ADMIN_PASSWORD = "replace-this-admin-password"
$env:DEFAULT_USER_PASSWORD = "replace-this-operator-password"
$env:SESSION_COOKIE_SECURE = "true"
.\.venv\Scripts\python.exe serve_api.py --host 127.0.0.1 --port 54837
```

After the users are seeded, sign in and immediately reset those bootstrap passwords to their final values.

### 3. Logging in

Use the dashboard login form or call:

```powershell
$body = @{ username = "admin"; password = "your-password" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:54837/api/auth/login" -ContentType "application/json" -Body $body -SessionVariable session
```

For normal operator use, the dashboard is the intended entry point.

### 4. Changing passwords

Current behavior:

- There is no self-service password change endpoint.
- Password changes are admin-initiated resets.

Available methods:

- Dashboard: `User Management` panel, admin only.
- API: `POST /api/admin/users/<user_id>/password`, admin session plus CSRF required.

Dashboard path:

1. Sign in as an admin.
2. Open `User Management`.
3. Find the target account.
4. Enter a new password.
5. Click `Reset password`.

API example:

```powershell
$login = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:54837/api/auth/login" -ContentType "application/json" -Body (@{ username = "admin"; password = "your-password" } | ConvertTo-Json) -SessionVariable adminSession
$csrf = $login.csrfToken

$headers = @{ "X-CSRF-Token" = $csrf; "Content-Type" = "application/json" }
$body = @{ newPassword = "new-strong-password" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:54837/api/admin/users/<USER_ID>/password" -WebSession $adminSession -Headers $headers -Body $body
```

Password rule:

- minimum length: 8 characters

### 5. Adding users

Available methods:

- Dashboard: `User Management` panel, admin only.
- API: `POST /api/admin/users`, admin session plus CSRF required.

Inputs:

- `username`
- `password`
- `role` (`user` or `admin`)

Username rules:

- letters, numbers, underscores, hyphens, and dots only
- max length 200
- unique, case-insensitive

### 6. Deactivating and reactivating users

Available methods:

- Dashboard: `User Management` panel, admin only.
- API: `POST /api/admin/users/<user_id>/deactivate` and `POST /api/admin/users/<user_id>/activate`

Behavior:

- Deactivation prevents login.
- Users are not deleted.
- Admins cannot deactivate their own currently signed-in account.

### 7. Understanding roles in practice

Use `user` for normal operators.

Use `admin` only for people who need to:

- review and approve requests
- manage users
- directly perform admin-session inventory actions

Use the admin API key only for admin automation, not routine dashboard use.

## Approval Workflow

### What goes through approval

Sensitive actions are modeled as change requests:

- `delete_item`
- `archive_item`
- `edit_quantity`
- `stock_correction`
- `mark_consumed`

### Lifecycle

1. Authenticated user submits `POST /api/requests`.
2. Request is stored in `data/change_requests.json` with status `pending`.
3. Admin reviews pending requests.
4. Admin either:
   - approves the request, which applies the change to inventory
   - rejects the request, which leaves inventory unchanged
5. Review metadata is stored on the request record.

### Visibility rules

- Standard users only see their own requests via `GET /api/requests`.
- Admins can see all requests via `GET /api/admin/requests`.

### Behavior detail

The normal `PUT /api/filaments/<id>` endpoint allows non-admin field edits, but if a non-admin tries to change `remainingWeight` directly, the API returns `403 approval_required`.

That means quantity changes should go through approval requests unless the caller is an admin.

### Admin review in the dashboard

The Streamlit dashboard has an admin review panel for:

- listing pending requests
- viewing old and new values
- adding an optional review note
- approving or rejecting

## Backup And Restore

### Access rule

Backup and restore are not exposed through the dashboard.

They are API-only admin operations and require:

- `X-Admin-API-Key`
- source IP allowed by `ADMIN_ALLOWED_IPS`

### Endpoints

- `GET /api/admin/backups`
- `POST /api/admin/backup`
- `POST /api/admin/restore`

### What gets backed up

When present, the backup ZIP includes:

- `data/filaments.json`
- `data/api_key.txt`
- `data/admin_api_key.txt`
- `data/session_secret.txt`
- `data/users.json`
- `data/change_requests.json`
- `data/idempotency_cache.json`
- `metadata.json` with per-file checksums

### Restore behavior

Restore does all of the following:

- validates the backup filename format
- validates the ZIP structure
- validates JSON payloads for managed JSON files
- verifies checksums when metadata includes them
- creates a `pre_restore` backup before overwriting live state if state already exists
- writes restored files atomically under lock
- reloads in-memory API key, admin API key, session secret, and idempotency cache after restore

That matters because the running API process starts using restored auth material immediately after a successful restore.

### Compatibility note

Older backups that contain only older state files are still accepted.

Tested compatibility includes a legacy backup containing only:

- `data/filaments.json`
- `data/api_key.txt`

In that case, newer state files that are not present in the archive are left unchanged.

### PowerShell examples

```powershell
$adminKey = (Get-Content .\data\admin_api_key.txt -Raw).Trim()
$headers = @{ "X-Admin-API-Key" = $adminKey; "Content-Type" = "application/json" }

# Create backup
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:54837/api/admin/backup" -Headers $headers -Body (@{ label = "before_change" } | ConvertTo-Json)

# List backups
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:54837/api/admin/backups" -Headers $headers

# Restore a specific backup
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:54837/api/admin/restore" -Headers $headers -Body (@{ filename = "inventory_backup_20260327_120000Z_before_change.zip" } | ConvertTo-Json)
```

## Security Controls In Place

### Session auth controls

- Username/password login with hashed passwords.
- Session-authenticated user actions.
- CSRF required on session-authenticated writes.
- Role-based access with admin-only session routes.

### API-key auth controls

- Separate standard API key and admin API key.
- Admin endpoints require `X-Admin-API-Key` only.
- Admin source IP allowlist via `ADMIN_ALLOWED_IPS`.
- Optional trusted-proxy IP resolution with `TRUST_PROXY=true`.
- Admin auth lockout after repeated failures.

### Operational protections

- Rate limiting for reads and writes.
- Maximum request body size.
- Maintenance mode for freezing non-admin writes.
- Persistent idempotency replay protection for mutating requests.
- Idempotency replay is scoped to the active auth context.
- Tamper-evident admin audit trail with verification endpoint.
- Response security headers and no-store headers on admin responses.

### Key rotation

These endpoints require the current admin API key:

- `POST /api/admin/api-key/rotate`
- `POST /api/admin/admin-api-key/rotate`

These operations are API-only.

## API Access Patterns

### Dashboard/session path

Use for:

- logging in
- adding filaments
- editing non-sensitive filament fields
- submitting approval requests
- admin approvals
- admin user management

Auth model:

- browser or session cookie
- `X-CSRF-Token` on writes

### API-key path

Use for:

- `POST /api/filaments/<id>/use`
- `POST /api/filaments/bulk-use`

Auth model:

- `X-API-Key`
- optional `Idempotency-Key`

### Admin API-key path

Use for:

- backup and restore
- maintenance mode
- audit retrieval and verification
- API key rotation

Auth model:

- `X-Admin-API-Key`
- admin IP allowlist still applies

## Handling Startup Validation Failures

If the app exits at startup, check these first.

### Invalid or insecure session-cookie settings

Symptoms:

- startup error mentioning `SESSION_COOKIE_SAMESITE`
- startup error requiring `SESSION_COOKIE_SECURE`

Fix:

- set `SESSION_COOKIE_SAMESITE` to `Lax`, `Strict`, or `None`
- if `None`, also set `SESSION_COOKIE_SECURE=true`
- in non-dev, if `HOST` is not loopback, set `SESSION_COOKIE_SECURE=true`

### Invalid `ADMIN_ALLOWED_IPS`

Symptoms:

- startup error mentioning an invalid allowlist entry

Fix:

- correct malformed IPs or CIDR entries
- use a comma-separated list such as `127.0.0.1,::1,192.168.1.0/24`

### Missing bootstrap passwords in non-dev

Symptoms:

- startup error about missing bootstrap credentials

Fix:

- either pre-provision `data/users.json` with valid users
- or set `DEFAULT_ADMIN_PASSWORD` and `DEFAULT_USER_PASSWORD` before first non-dev startup

### Blank or weak persisted secret files

Symptoms:

- startup error mentioning empty or too-short API key, admin API key, or session secret files

Fix:

- restore valid secret material from backup
- or remove only the invalid key or secret file and let the app regenerate it on startup

Be careful: deleting a key file rotates that credential and can break existing clients until they are updated.

### Corrupt or invalid `users.json`

Symptoms:

- startup error about malformed users JSON
- startup error about missing `passwordHash`, invalid role, or missing required active users

Fix:

- restore a known-good backup
- or repair `data/users.json` so active users are structurally valid

## Dashboard vs API Coverage

Implemented in the dashboard:

- login and logout
- session-based inventory work
- approval request submission
- admin approval review
- admin user management

Not exposed in the dashboard:

- backup create, list, and restore
- API key rotation
- admin API key rotation
- maintenance mode toggle
- admin audit retrieval and verification

Those tasks currently go through the API.

## Tests And Verification

Run all tests:

```powershell
python -m pytest
```

Tests now live under the `tests/` folder, and `pytest.ini` points pytest there by default.

Test count when this README was last updated:

```text
209 passed
```

Run the full pre-production audit:

```powershell
run_preproduction_audit.bat
```

That script runs:

- `pytest`
- `ruff`
- `bandit`
- `pip-audit`

Developer-only utility scripts are being grouped under `tools/`. The metric baseline collector now lives at `tools/measure_baseline.py`, while `run_baseline_check.bat` stays at the repo root as the Windows wrapper.

## Endpoint Summary

| Method | Path | Auth |
|---|---|---|
| `POST` | `/api/auth/login` | username and password |
| `POST` | `/api/auth/logout` | session + CSRF |
| `GET` | `/api/auth/me` | session |
| `POST` | `/api/filaments` | session + CSRF |
| `PUT` | `/api/filaments/<id>` | session + CSRF |
| `DELETE` | `/api/filaments/<id>` | admin session + CSRF |
| `POST` | `/api/filaments/<id>/use` | `X-API-Key` |
| `POST` | `/api/filaments/bulk-use` | `X-API-Key` |
| `POST` | `/api/requests` | session + CSRF |
| `GET` | `/api/requests` | session |
| `GET` | `/api/admin/requests` | admin session |
| `POST` | `/api/admin/requests/<id>/approve` | admin session + CSRF |
| `POST` | `/api/admin/requests/<id>/reject` | admin session + CSRF |
| `GET` | `/api/admin/users` | admin session |
| `POST` | `/api/admin/users` | admin session + CSRF |
| `POST` | `/api/admin/users/<id>/deactivate` | admin session + CSRF |
| `POST` | `/api/admin/users/<id>/activate` | admin session + CSRF |
| `POST` | `/api/admin/users/<id>/password` | admin session + CSRF |
| `GET` | `/api/admin/backups` | `X-Admin-API-Key` |
| `POST` | `/api/admin/backup` | `X-Admin-API-Key` |
| `POST` | `/api/admin/restore` | `X-Admin-API-Key` |
| `POST` | `/api/admin/api-key/rotate` | `X-Admin-API-Key` |
| `POST` | `/api/admin/admin-api-key/rotate` | `X-Admin-API-Key` |

## Operator Notes

- If you seed default users, change those passwords immediately.
- Treat `data/admin_api_key.txt` as highly sensitive. It controls restore and key rotation.
- Backups now include user accounts and auth material; store them accordingly.
- A restore can change the active runtime keys immediately. Be ready to update operator scripts and API clients if the restored state contains older keys.