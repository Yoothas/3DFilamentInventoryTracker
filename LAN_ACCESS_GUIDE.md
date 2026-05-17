# LAN Access Guide

This project supports two LAN access modes:

- direct dashboard mode on `:54838`, which is the current launcher default
- friendly URL reverse-proxy mode with Caddy on port `80`

Direct mode remains the simplest path.

If you want a cleaner LAN URL such as `http://filamentdashboard`, use the Caddy reverse-proxy mode documented below.

## Direct Dashboard Mode

This project is safest and simplest on a LAN when:

- the Flask API stays bound to `127.0.0.1` on the host PC
- the Streamlit dashboard is bound to `0.0.0.0`
- laptops on the LAN open the Streamlit dashboard only

That is the architecture verified in this review copy.

## Recommended Architecture

### Direct Mode

- Host-local API: `http://127.0.0.1:54837`
- LAN-facing dashboard: `http://<HOSTNAME>:54838` or `http://<HOST_LAN_IP>:54838`
- Dashboard-to-API traffic is server-side from Streamlit to Flask on the host PC.
- Browser users on laptops do not need direct access to the Flask API port for normal dashboard use.

Why this matters:

- the dashboard can keep using `API_BASE_URL=http://127.0.0.1:54837`
- Flask session cookies stay host-local to the Streamlit server process
- opening the dashboard by IP or host name does not change Flask cookie behavior
- only one LAN-facing port needs to be opened for normal users

### Friendly URL Mode With Caddy

Preferred reverse-proxy topology:

```text
Browser on LAN laptop
http://filamentdashboard
	|
	v
Host PC Caddy on port 80
	|
	v
reverse_proxy 127.0.0.1:54838
	|
	v
Streamlit dashboard
	|
	v
server-side requests to Flask API on 127.0.0.1:54837
```

Recommended bind model for friendly URL mode:

- Flask API: `127.0.0.1:54837`
- Streamlit dashboard: `127.0.0.1:54838`
- Caddy reverse proxy: `:80`

This keeps both Python services host-local while exposing only the Caddy listener to the LAN.

## Host PC Commands

Run these on the real host PC from the project root.

First-time setup:

```powershell
Set-Location 'D:\Code\FilamentInventory 1.0'
.\setup_host_environment.bat
```

Normal start:

```powershell
Set-Location 'D:\Code\FilamentInventory 1.0'
$env:FILAMENT_API_HOST = '127.0.0.1'
$env:FILAMENT_DASHBOARD_HOST = '0.0.0.0'
.\start_host_services.bat
```

Status check:

```powershell
Set-Location 'D:\Code\FilamentInventory 1.0'
.\check_host_services.bat
```

Shutdown:

```powershell
Set-Location 'D:\Code\FilamentInventory 1.0'
.\stop_host_services.bat
```

## Friendly URL With Caddy Reverse Proxy

This project now includes:

- `Caddyfile`
- `start_proxy.bat`
- `stop_proxy.bat`
- `check_proxy.bat`

These files assume Caddy is installed either:

- on `PATH`
- at `D:\Code\FilamentInventory 1.0\caddy\caddy.exe`
- at `D:\Code\FilamentInventory 1.0\caddy.exe`

Easy Windows install option:

```powershell
winget install --id CaddyServer.Caddy --accept-source-agreements --accept-package-agreements --silent
```

The proxy scripts also detect the standard WinGet package path automatically after installation.

### Recommended host-PC steps

1. Start the API and dashboard in proxy-only mode:

```powershell
Set-Location 'D:\Code\FilamentInventory 1.0'
$env:FILAMENT_API_HOST = '127.0.0.1'
$env:FILAMENT_DASHBOARD_HOST = '127.0.0.1'
.\start_host_services.bat
```

2. Start the reverse proxy:

```powershell
Set-Location 'D:\Code\FilamentInventory 1.0'
.\start_proxy.bat
```

3. Check proxy status locally:

```powershell
Set-Location 'D:\Code\FilamentInventory 1.0'
.\check_proxy.bat
```

4. Stop the reverse proxy when needed:

```powershell
Set-Location 'D:\Code\FilamentInventory 1.0'
.\stop_proxy.bat
```

### Local test URLs in proxy mode

- direct dashboard: `http://127.0.0.1:54838`
- proxied dashboard via Caddy: `http://127.0.0.1`
- proxied dashboard via local host name if mapped: `http://filamentdashboard`

### Why root-path reverse proxying is low-risk here

- the dashboard already relays API requests server-side to `http://127.0.0.1:54837`
- the browser does not need direct LAN access to the Flask API port
- Streamlit is served at the site root, so no `baseUrlPath` rewrite is needed
- Caddy supports WebSocket upgrades automatically for Streamlit's live connection path

## Ports Used

- `54837/TCP`: Flask API. Recommended to remain host-local only.
- `54838/TCP`: Streamlit dashboard. Recommended LAN-facing port.
- `80/TCP`: optional Caddy reverse-proxy listener for friendly LAN URLs.

## URLs To Test From Another Laptop

Use the real host PC's actual name or LAN IP.

Primary dashboard URLs:

- `http://<HOSTNAME>:54838`
- `http://<HOST_LAN_IP>:54838`

Example based on this review PC only:

- `http://YOOTHASPC:54838`
- `http://192.168.1.18:54838`

Avoid using the review-only link-local address `169.254.171.100`.

Do not rely on direct browser access to the API from laptops for normal use.

For friendly URL mode, the intended laptop URL is:

- `http://filamentdashboard`

## Firewall Requirements

Required for standard LAN dashboard access:

- allow inbound TCP `54838` on the host PC for the `Private` network profile

Required for friendly URL mode:

- allow inbound TCP `80` on the host PC for the `Private` network profile

Suggested command to add the rule manually:

```powershell
netsh advfirewall firewall add rule name="Filament Dashboard Caddy HTTP" dir=in action=allow protocol=TCP localport=80 profile=private
```

To remove that rule later:

```powershell
netsh advfirewall firewall delete rule name="Filament Dashboard Caddy HTTP"
```

Usually not required for standard dashboard users:

- inbound TCP `54837`
- inbound TCP `54838` when the dashboard is bound to `127.0.0.1` behind Caddy

Open `54837` only if you intentionally want direct LAN API clients. For normal operator/admin use through Streamlit, keep the API local-only.

No firewall rules were changed automatically during this review.

## API Exposure Guidance

Recommended:

- keep `FILAMENT_API_HOST=127.0.0.1`
- expose only the dashboard to the LAN
- in friendly URL mode, expose only Caddy on port `80`

If you change the API bind host to a non-loopback address:

- non-dev startup requires `SESSION_COOKIE_SECURE=true`
- browser-based session auth to that API becomes an HTTPS problem, not just a bind-address problem
- you should treat that as a separate deployment design, ideally behind a reverse proxy/TLS terminator

## Friendly Name Options

### 1. Router DHCP reservation + router local DNS

Pros:

- cleanest user experience
- stable host IP
- one friendly host name for all laptops
- no per-device edits once the router supports it

Cons:

- depends on router capability
- router admin access required

Recommended use:

- best option for this project if your router can reserve the host PC's IP and resolve a local DNS name
- recommended mapping for friendly URL mode: `filamentdashboard -> <HOST_PC_LAN_IP>`

### 2. Windows computer name / NetBIOS name

Pros:

- usually available with no extra setup
- simple for a small Windows-only LAN

Cons:

- name resolution can be inconsistent across subnets or mixed device types
- slower or less reliable than real local DNS on some networks

Recommended use:

- practical fallback when router local DNS is not available
- if you want Caddy to answer the Windows PC name on port `80`, add that host name to `Caddyfile` intentionally

### 3. mDNS `.local` name

Pros:

- human-friendly when supported
- useful on Apple-heavy networks

Cons:

- Windows support is inconsistent unless Bonjour or equivalent is installed
- not a good default assumption for unmanaged Windows laptops

Recommended use:

- only if you already know `.local` resolution works reliably on every laptop that will use the dashboard

### 4. Manual hosts file on each laptop

Pros:

- deterministic
- works even without router DNS support

Cons:

- operationally tedious
- must be updated on every laptop if the host IP changes
- admin access required on every client device

Recommended use:

- only for small, fixed environments when better naming options are unavailable

Hosts file path on each Windows laptop:

- `C:\Windows\System32\drivers\etc\hosts`

Example entry:

```text
<HOST_PC_LAN_IP> filamentdashboard
```

Then open:

- `http://filamentdashboard`

### 5. Internal reverse proxy with one clean URL

Pros:

- cleanest long-term URL strategy
- can centralize TLS later
- can front both dashboard and any future API exposure consistently

Cons:

- highest operational complexity
- more moving parts to maintain
- overkill for a small single-host LAN dashboard unless you already run a proxy stack

Recommended use:

- recommended if you want a clean LAN URL and do not want users remembering `:54838`

## Recommendation

Recommended option for this project:

1. Keep the Flask API loopback-only on the host PC.
2. If you want the cleanest LAN URL, run Streamlit on `127.0.0.1:54838` and put Caddy in front on port `80`.
3. Use router DHCP reservation plus router local DNS if available.
4. Map `filamentdashboard -> <HOST_PC_LAN_IP>` in router DNS when possible.
5. Use a Windows hosts-file entry per laptop only if router local DNS is unavailable.
6. Keep the existing direct `:54838` mode as the fallback path.

## Manual Checks On The Real Host PC

- Confirm the real host PC name and active LAN IPv4 address.
- Confirm `check_host_services.bat` returns success on the real host PC.
- Confirm another laptop can open `http://<HOSTNAME>:54838`.
- Confirm another laptop can log in with a normal operator account.
- Confirm an admin account can reach admin review/user-management panels from another laptop.
- Confirm Windows Firewall allows inbound `54838/TCP` on the `Private` profile.
- If using Caddy, confirm Windows Firewall allows inbound `80/TCP` on the `Private` profile.
- If using Caddy, confirm `http://127.0.0.1` works locally on the host PC.
- If using friendly name mapping, confirm another laptop can open `http://filamentdashboard`.
- Confirm the real host PC does not still use default operator/admin passwords.
- If you truly need direct LAN API clients, design that separately with explicit bind, firewall, and HTTPS decisions.