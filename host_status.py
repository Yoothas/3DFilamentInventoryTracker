#!/usr/bin/env python3
"""Status checks for the Windows launcher services."""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from runtime_defaults import (
    DEFAULT_API_LOG_FILE,
    DEFAULT_API_WINDOW_TITLE,
    DEFAULT_LOCAL_HOST,
    DEFAULT_OPERATOR_API_PORT,
    DEFAULT_OPERATOR_DASHBOARD_PORT,
    DEFAULT_SHUTDOWN_LOG_FILE,
    DEFAULT_STARTUP_LOG_FILE,
    DEFAULT_DASHBOARD_WINDOW_TITLE,
)

PROJECT_DIR = Path(__file__).parent
LOG_DIR = PROJECT_DIR / 'logs'
DEFAULT_API_HOST = os.environ.get('FILAMENT_API_HOST', DEFAULT_LOCAL_HOST).strip() or DEFAULT_LOCAL_HOST
DEFAULT_DASHBOARD_HOST = os.environ.get('FILAMENT_DASHBOARD_HOST', DEFAULT_LOCAL_HOST).strip() or DEFAULT_LOCAL_HOST
DEFAULT_API_PORT = DEFAULT_OPERATOR_API_PORT
DEFAULT_DASHBOARD_PORT = DEFAULT_OPERATOR_DASHBOARD_PORT
DEFAULT_TIMEOUT_SECONDS = 3.0
DEFAULT_SUBPROCESS_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class EndpointStatus:
    label: str
    url: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class ManagedProcess:
    pid: int
    parent_pid: int
    name: str
    command_line: str


def recommended_actions(
    api_launcher_ok: bool,
    dash_launcher_ok: bool,
    api_status: EndpointStatus,
    dash_status: EndpointStatus,
) -> list[str]:
    actions: list[str] = []

    if not api_launcher_ok and not dash_launcher_ok and not api_status.ok and not dash_status.ok:
        return [
            'Project-owned host services do not appear to be running.',
            'Start them with start_host_services.bat.',
            'If startup fails, review logs/startup.log and the launcher windows.',
        ]

    if api_launcher_ok and not api_status.ok:
        actions.append('API launcher process was detected but the API health URL is not reachable; review logs/startup.log and the API process.')

    if dash_launcher_ok and not dash_status.ok:
        actions.append('Dashboard launcher process was detected but the dashboard URL is not reachable; review logs/startup.log and the dashboard process.')

    if api_status.ok and not api_launcher_ok:
        actions.append('API URL is reachable without a matching project-owned launcher process; this may be a manual run or a stale listener on the same port.')

    if dash_status.ok and not dash_launcher_ok:
        actions.append('Dashboard URL is reachable without a matching project-owned launcher process; this may be a manual run or a stale listener on the same port.')

    if (api_launcher_ok or dash_launcher_ok) and not actions:
        actions.append('Project-owned launcher processes were detected and reachability checks passed for the available services.')

    if not actions:
        actions.append('Run check_host_services.bat again after startup, then use stop_host_services.bat only for windows started by the launcher.')

    return actions


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='Check API/dashboard windows and local URL reachability.',
    )
    parser.add_argument('--api-host', default=DEFAULT_API_HOST)
    parser.add_argument('--api-port', type=int, default=DEFAULT_API_PORT)
    parser.add_argument('--dashboard-host', default=DEFAULT_DASHBOARD_HOST)
    parser.add_argument('--dashboard-port', type=int, default=DEFAULT_DASHBOARD_PORT)
    parser.add_argument('--api-window-title', default=DEFAULT_API_WINDOW_TITLE)
    parser.add_argument('--dashboard-window-title', default=DEFAULT_DASHBOARD_WINDOW_TITLE)
    parser.add_argument('--timeout-seconds', type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument('--subprocess-timeout-seconds', type=float, default=DEFAULT_SUBPROCESS_TIMEOUT_SECONDS)
    parser.add_argument('--stop', action='store_true', help='Stop project-owned API and dashboard processes on the configured ports.')
    return parser.parse_args(argv)


def _run_subprocess(command: Sequence[str], timeout_seconds: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout_seconds,
    )


def _normalize_text(value: str) -> str:
    return str(value or '').replace('/', '\\').lower()


def _parse_json_payload(raw_payload: str) -> list[dict[str, object]]:
    raw = str(raw_payload or '').strip()
    if not raw:
        return []

    payload = json.loads(raw)
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        return [payload]
    return []


def _query_project_processes(timeout_seconds: float) -> list[ManagedProcess]:
    project_dir = str(PROJECT_DIR).replace("'", "''")
    script = (
        f"$project = '{project_dir}'; "
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.CommandLine -and $_.CommandLine.ToLower().Contains($project.ToLower()) } | "
        "Select-Object ProcessId, ParentProcessId, Name, CommandLine | "
        "ConvertTo-Json -Compress"
    )

    try:
        result = _run_subprocess(['powershell', '-NoProfile', '-Command', script], timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f'process lookup timed out: {exc}') from exc

    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or 'process lookup failed').strip())

    try:
        rows = _parse_json_payload(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f'process lookup returned invalid JSON: {exc}') from exc

    processes: list[ManagedProcess] = []
    for row in rows:
        try:
            pid = int(row.get('ProcessId', 0) or 0)
            parent_pid = int(row.get('ParentProcessId', 0) or 0)
        except (TypeError, ValueError):
            continue

        if pid <= 0:
            continue

        processes.append(
            ManagedProcess(
                pid=pid,
                parent_pid=parent_pid,
                name=str(row.get('Name', '') or ''),
                command_line=str(row.get('CommandLine', '') or ''),
            )
        )

    return processes


def _find_matching_processes(markers: Sequence[str], timeout_seconds: float) -> list[ManagedProcess]:
    normalized_markers = tuple(_normalize_text(marker) for marker in markers if str(marker or '').strip())
    if not normalized_markers:
        return []

    matches: list[ManagedProcess] = []
    for process in _query_project_processes(timeout_seconds):
        normalized_command = _normalize_text(process.command_line)
        if all(marker in normalized_command for marker in normalized_markers):
            matches.append(process)
    return matches


def _find_listening_pids(port: int, timeout_seconds: float) -> list[int]:
    try:
        result = _run_subprocess(['netstat', '-ano', '-p', 'tcp'], timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f'netstat timed out: {exc}') from exc

    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or 'netstat failed').strip())

    pids: set[int] = set()
    for line in result.stdout.splitlines():
        columns = line.split()
        if len(columns) < 5 or columns[0].upper() != 'TCP':
            continue

        state = columns[3].upper()
        if state != 'LISTENING':
            continue

        local_address = columns[1]
        try:
            local_port = int(local_address.rsplit(':', 1)[-1])
            pid = int(columns[4])
        except (IndexError, TypeError, ValueError):
            continue

        if local_port == port:
            pids.add(pid)

    return sorted(pids)


def _matching_listener_processes(
    port: int,
    markers: Sequence[str],
    timeout_seconds: float,
) -> tuple[list[ManagedProcess], list[ManagedProcess], list[int]]:
    matching_processes = _find_matching_processes(markers, timeout_seconds)
    listening_pids = _find_listening_pids(port, timeout_seconds)
    listening_pid_set = set(listening_pids)
    matching_listeners = [process for process in matching_processes if process.pid in listening_pid_set]
    return matching_processes, matching_listeners, listening_pids


def _format_pid_detail(pids: Sequence[int]) -> str:
    return ', '.join(str(pid) for pid in pids) if pids else '<none>'


def api_process_markers(port: int) -> tuple[str, str]:
    return ('serve_api.py', f'--port {port}')


def dashboard_process_markers(port: int) -> tuple[str, str]:
    return ('dashboard.py', f'--server.port {port}')


def parse_tasklist_csv(raw_output: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    reader = csv.reader(io.StringIO(raw_output or ''))
    for columns in reader:
        if len(columns) < 9:
            continue
        rows.append(
            {
                'image': columns[0],
                'pid': columns[1],
                'session_name': columns[2],
                'session_num': columns[3],
                'mem_usage': columns[4],
                'status': columns[5],
                'user_name': columns[6],
                'cpu_time': columns[7],
                'window_title': columns[8],
            }
        )
    return rows


def find_window_title_matches(raw_output: str, expected_title: str) -> list[dict[str, str]]:
    title = str(expected_title or '').strip()
    if not title:
        return []
    matches: list[dict[str, str]] = []
    for row in parse_tasklist_csv(raw_output):
        if row['window_title'].startswith(title):
            matches.append(row)
    return matches


def query_tasklist(timeout_seconds: float) -> str:
    try:
        result = _run_subprocess(['tasklist', '/v', '/fo', 'csv', '/nh'], timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f'tasklist timed out: {exc}') from exc

    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or 'tasklist failed').strip())
    return result.stdout


def check_window_status(
    expected_title: str,
    raw_output: str | None = None,
    timeout_seconds: float = DEFAULT_SUBPROCESS_TIMEOUT_SECONDS,
) -> tuple[bool, str]:
    try:
        output = raw_output if raw_output is not None else query_tasklist(timeout_seconds)
    except Exception as exc:
        return False, f'tasklist unavailable: {exc}'

    matches = find_window_title_matches(output, expected_title)
    if not matches:
        return False, 'not found'

    pids = ', '.join(row['pid'] for row in matches if row.get('pid'))
    return True, f'found {len(matches)} window(s); pid={pids}' if pids else f'found {len(matches)} window(s)'


def check_launcher_status(
    expected_title: str,
    port: int,
    markers: Sequence[str],
    timeout_seconds: float,
) -> tuple[bool, str]:
    window_ok, window_detail = check_window_status(expected_title, timeout_seconds=timeout_seconds)
    if window_ok:
        return True, window_detail

    try:
        matching_processes, matching_listeners, listening_pids = _matching_listener_processes(
            port,
            markers,
            timeout_seconds,
        )
    except Exception as exc:
        return False, f'{window_detail}; process lookup failed: {exc}'

    if matching_listeners:
        return True, f'project-owned listener pid={_format_pid_detail([process.pid for process in matching_listeners])} (no titled window)'

    if matching_processes:
        return False, f'project process found without active listener; pid={_format_pid_detail([process.pid for process in matching_processes])}'

    if listening_pids:
        return False, f'listener present on port {port} but not owned by this project; pid={_format_pid_detail(listening_pids)}'

    return False, window_detail


def stop_service(port: int, markers: Sequence[str], timeout_seconds: float) -> tuple[bool, str]:
    try:
        matching_processes, _, listening_pids = _matching_listener_processes(port, markers, timeout_seconds)
    except Exception as exc:
        return False, f'process lookup failed: {exc}'

    if not matching_processes:
        if listening_pids:
            return False, f'listener present on port {port} but it is not owned by this project; pid={_format_pid_detail(listening_pids)}'
        return True, 'not found'

    target_pids = sorted({process.pid for process in matching_processes}, reverse=True)
    for pid in target_pids:
        try:
            _run_subprocess(['taskkill', '/PID', str(pid), '/F', '/T'], timeout_seconds)
        except subprocess.TimeoutExpired:
            return False, f'timed out while stopping pid={pid}'

    try:
        remaining_processes, _, remaining_listeners = _matching_listener_processes(port, markers, timeout_seconds)
    except Exception as exc:
        return False, f'stop verification failed: {exc}'

    if remaining_processes:
        return False, f'remaining project process pid={_format_pid_detail([process.pid for process in remaining_processes])}'

    if remaining_listeners:
        return False, f'remaining listener pid={_format_pid_detail(remaining_listeners)}'

    return True, f'stopped pid={_format_pid_detail(target_pids)}'


def _http_get(url: str, timeout_seconds: float):
    request = Request(url, headers={'Accept': 'application/json, text/html;q=0.9, */*;q=0.8'})
    return urlopen(request, timeout=timeout_seconds)  # nosec B310


def check_api_health(url: str, timeout_seconds: float) -> EndpointStatus:
    try:
        with _http_get(url, timeout_seconds) as response:
            body = response.read().decode('utf-8', errors='replace')
            if response.status != 200:
                return EndpointStatus('API health', url, False, f'http {response.status}')
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                return EndpointStatus('API health', url, False, 'invalid JSON response')
            if payload.get('status') == 'ok':
                return EndpointStatus('API health', url, True, str(payload.get('message', 'ok') or 'ok'))
            return EndpointStatus('API health', url, False, f"unexpected payload status={payload.get('status', '<missing>')}")
    except HTTPError as exc:
        return EndpointStatus('API health', url, False, f'http {exc.code}')
    except URLError as exc:
        return EndpointStatus('API health', url, False, f'unreachable: {exc.reason}')
    except Exception as exc:
        return EndpointStatus('API health', url, False, f'error: {exc}')


def check_dashboard_root(url: str, timeout_seconds: float) -> EndpointStatus:
    try:
        with _http_get(url, timeout_seconds) as response:
            if 200 <= response.status < 400:
                return EndpointStatus('Dashboard root', url, True, f'http {response.status}')
            return EndpointStatus('Dashboard root', url, False, f'http {response.status}')
    except HTTPError as exc:
        return EndpointStatus('Dashboard root', url, False, f'http {exc.code}')
    except URLError as exc:
        return EndpointStatus('Dashboard root', url, False, f'unreachable: {exc.reason}')
    except Exception as exc:
        return EndpointStatus('Dashboard root', url, False, f'error: {exc}')


def _print_status_result(label: str, ok: bool, detail: str) -> None:
    marker = '[OK]' if ok else '[WARN]'
    print(f'{marker} {label}: {detail}')


def _print_endpoint_result(status: EndpointStatus) -> None:
    marker = '[OK]' if status.ok else '[WARN]'
    print(f'{marker} {status.label}: {status.url} ({status.detail})')


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    if args.stop:
        api_ok, api_detail = stop_service(args.api_port, api_process_markers(args.api_port), args.subprocess_timeout_seconds)
        dash_ok, dash_detail = stop_service(
            args.dashboard_port,
            dashboard_process_markers(args.dashboard_port),
            args.subprocess_timeout_seconds,
        )
        _print_status_result('API process', api_ok, api_detail)
        _print_status_result('Dashboard process', dash_ok, dash_detail)
        return 0 if api_ok and dash_ok else 1

    api_health_url = f'http://{args.api_host}:{args.api_port}/'
    dashboard_url = f'http://{args.dashboard_host}:{args.dashboard_port}'

    print('==========================================')
    print(' Host Service Status')
    print('==========================================')
    print(f'Project: {PROJECT_DIR}')
    print(f'API log: {LOG_DIR / DEFAULT_API_LOG_FILE}')
    print(f'Startup log: {LOG_DIR / DEFAULT_STARTUP_LOG_FILE}')
    print(f'Shutdown log: {LOG_DIR / DEFAULT_SHUTDOWN_LOG_FILE}')
    print()

    api_launcher_ok, api_launcher_detail = check_launcher_status(
        args.api_window_title,
        args.api_port,
        api_process_markers(args.api_port),
        args.subprocess_timeout_seconds,
    )
    dash_launcher_ok, dash_launcher_detail = check_launcher_status(
        args.dashboard_window_title,
        args.dashboard_port,
        dashboard_process_markers(args.dashboard_port),
        args.subprocess_timeout_seconds,
    )
    _print_status_result('API launcher', api_launcher_ok, api_launcher_detail)
    _print_status_result('Dashboard launcher', dash_launcher_ok, dash_launcher_detail)

    api_status = check_api_health(api_health_url, args.timeout_seconds)
    dash_status = check_dashboard_root(dashboard_url, args.timeout_seconds)
    _print_endpoint_result(api_status)
    _print_endpoint_result(dash_status)

    print()
    print('Service URLs:')
    print(f'  API health: {api_health_url}')
    print(f'  Dashboard:  {dashboard_url}')

    print()
    print('Next steps:')
    for action in recommended_actions(api_launcher_ok, dash_launcher_ok, api_status, dash_status):
        print(f'  - {action}')

    everything_ok = api_launcher_ok and dash_launcher_ok and api_status.ok and dash_status.ok
    return 0 if everything_ok else 1


if __name__ == '__main__':
    raise SystemExit(main())