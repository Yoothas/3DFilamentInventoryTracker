import colorsys
import hashlib
import html
import json
import os
import re
import time
from typing import Any, Dict, Iterable, List

import pandas as pd
import plotly.express as px
import requests
import streamlit as st
import streamlit.components.v1 as components

from models import (
    build_brand_summary,
    build_color_summary,
    parse_brand_values,
    parse_color_values,
)
from storage import remaining_ratio

# Page configuration
st.set_page_config(
    page_title="3D Filament Inventory",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS
st.markdown("""
<style>
    :root {
        --fi-ink: #17322c;
        --fi-accent: #1d7667;
        --fi-accent-soft: #e6f4f0;
        --fi-border: #c9dfd8;
        --fi-warn-bg: #fff5d9;
        --fi-warn-border: #d1a334;
        --fi-danger-bg: #fff0ec;
        --fi-danger-border: #c95c39;
    }
    .low-stock {
        background-color: #ffebee;
        padding: 10px;
        border-radius: 5px;
        border-left: 4px solid #f44336;
    }
    .metric-card {
        background-color: #f5f5f5;
        padding: 20px;
        border-radius: 10px;
        text-align: center;
    }
        .loader-screen {
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: 12px;
                padding: 20px 0 30px;
        }
        .loader {
            --r1: 154%;
            --r2: 68.5%;
            width: 60px;
            aspect-ratio: 1;
            border-radius: 50%;
            background:
                radial-gradient(var(--r1) var(--r2) at top   ,#0000 79.5%,#269af2 80%),
                radial-gradient(var(--r1) var(--r2) at bottom,#269af2 79.5%,#0000 80%),
                radial-gradient(var(--r1) var(--r2) at top   ,#0000 79.5%,#269af2 80%),
                #ccc;
            background-size: 50.5% 220%;
            background-position: -100% 0%,0% 0%,100% 0%;
            background-repeat:no-repeat;
            animation: l9 2s infinite linear;
        }
        @keyframes l9 {
                33%  {background-position:    0% 33% ,100% 33% ,200% 33% }
                66%  {background-position: -100%  66%,0%   66% ,100% 66% }
                100% {background-position:    0% 100%,100% 100%,200% 100%}
        }
        .auth-gate {
            border: 1px solid var(--fi-border);
            border-radius: 20px;
            padding: 28px;
            margin-bottom: 18px;
            background:
                radial-gradient(circle at top right, rgba(29, 118, 103, 0.14), transparent 35%),
                linear-gradient(135deg, #f9fcfb 0%, #eef7f4 100%);
        }
        .auth-gate-eyebrow {
            margin: 0 0 6px;
            color: var(--fi-accent);
            font-size: 0.8rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
        }
        .auth-gate h2 {
            margin: 0 0 10px;
            color: var(--fi-ink);
            font-size: 1.9rem;
        }
        .auth-gate p {
            margin: 0;
            color: #35544d;
            font-size: 1rem;
            line-height: 1.5;
        }
        .status-chip {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            margin-bottom: 10px;
            padding: 6px 12px;
            border-radius: 999px;
            font-size: 0.9rem;
            font-weight: 600;
        }
        .status-chip-online {
            background: var(--fi-accent-soft);
            color: var(--fi-accent);
            border: 1px solid var(--fi-border);
        }
        .status-chip-offline {
            background: var(--fi-danger-bg);
            color: #8e3a22;
            border: 1px solid #e5b3a4;
        }
        .value-chip-block {
            margin-top: 0.35rem;
        }
        .value-chip-label {
            margin-bottom: 0.25rem;
            color: #35544d;
            font-size: 0.78rem;
            font-weight: 600;
        }
        .value-chip-list {
            display: flex;
            flex-wrap: wrap;
            gap: 0.35rem 0.45rem;
        }
        .value-chip {
            display: inline-flex;
            align-items: center;
            padding: 0.18rem 0.55rem;
            border-radius: 999px;
            background: var(--fi-accent-soft);
            border: 1px solid var(--fi-border);
            color: var(--fi-ink);
            font-size: 0.8rem;
            line-height: 1.25;
            font-weight: 600;
            white-space: nowrap;
        }
        div[data-testid="stElementContainer"][class*="st-key-toggle_bundle_"] button[data-testid="stBaseButton-secondary"] {
            justify-content: flex-start;
            text-align: left;
        }
        div[data-testid="stElementContainer"][class*="st-key-toggle_bundle_"] button[data-testid="stBaseButton-secondary"] > div,
        div[data-testid="stElementContainer"][class*="st-key-toggle_bundle_"] button[data-testid="stBaseButton-secondary"] span[data-has-shortcut="false"],
        div[data-testid="stElementContainer"][class*="st-key-toggle_bundle_"] button[data-testid="stBaseButton-secondary"] div[data-testid="stMarkdownContainer"] {
            width: 100%;
        }
        div[data-testid="stElementContainer"][class*="st-key-toggle_bundle_"] button[data-testid="stBaseButton-secondary"] div[data-testid="stMarkdownContainer"] p {
            text-align: left;
        }
</style>
""", unsafe_allow_html=True)

LOADER_MESSAGE_KEY = "_loader_message"
DEFAULT_LOADER_MESSAGE = "Loading filament inventory..."
API_HOST = os.environ.get("API_HOST", "127.0.0.1").strip() or "127.0.0.1"
API_PORT = int(os.environ.get("API_PORT", "54837"))
API_BASE_URL = os.environ.get("API_BASE_URL", f"http://{API_HOST}:{API_PORT}").rstrip("/")
API_TIMEOUT_SECONDS = 10
AUTH_USER_KEY = "_auth_user"
CSRF_TOKEN_KEY = "_csrf_token"
HTTP_SESSION_KEY = "_http_session"
AUTH_BOOTSTRAPPED_KEY = "_auth_bootstrapped"
AUTH_NOTICE_MESSAGE_KEY = '_auth_notice_message'
SPLIT_TOTAL_TOLERANCE = 0.05
EXPANDED_GROUP_STATE_KEY = 'expanded_group_id'
EXPANDED_ITEM_STATE_KEY = 'expanded_item_id'
ACTIVE_ACTION_ITEM_STATE_KEY = 'active_action_item_id'
EXPANDED_BUNDLE_GROUPS_STATE_KEY = 'expanded_bundle_groups'
ACTIVE_BUNDLE_GROUP_STATE_KEY = 'active_bundle_key'
ACTIVE_SPOOL_ID_STATE_KEY = 'active_spool_id'
PENDING_DELETE_SPOOL_ID_STATE_KEY = 'pending_delete_spool_id'
EDITING_SPOOL_ID_STATE_KEY = 'editing_spool_id'
SCROLL_ANCHOR_STATE_KEY = 'scroll_anchor_item_id'
SESSION_EXPIRED_MESSAGE = 'Your session expired. Please sign in again.'
UNKNOWN_COLOR_HEX = '#455A64'
SAFE_HEX_COLOR_RE = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$')
COLOR_PARSE_MODIFIERS = {
    'silk',
    'luminous',
    'transparent',
    'translucent',
    'clear',
}
COMMON_COLOR_HEX_MAP = {
    'black': '#111111',
    'white': '#F5F5F5',
    'red': '#D32F2F',
    'green': '#2E7D32',
    'light green': '#8BC34A',
    'lime': '#76FF03',
    'blue': '#1976D2',
    'cyan': '#00ACC1',
    'silk blue': '#2196F3',
    'yellow': '#FDD835',
    'orange': '#F57C00',
    'orange luminous': '#FFB300',
    'green luminous': '#76FF03',
    'red luminous': '#FF1744',
    'silver': '#B0BEC5',
    'transparent': '#E0F7FA',
    'gray': '#757575',
    'grey': '#757575',
    'purple': '#7B1FA2',
    'dark purple': '#4A148C',
    'violet': '#8E24AA',
    'pink': '#EC407A',
    'brown': '#795548',
    'gold': '#D4AF37',
    'natural': '#E8DCC2',
}
COLOR_NAME_FALLBACKS = [
    ('green luminous', COMMON_COLOR_HEX_MAP['green luminous']),
    ('orange luminous', COMMON_COLOR_HEX_MAP['orange luminous']),
    ('red luminous', COMMON_COLOR_HEX_MAP['red luminous']),
    ('light green', COMMON_COLOR_HEX_MAP['light green']),
    ('silk blue', COMMON_COLOR_HEX_MAP['silk blue']),
    ('transparent', COMMON_COLOR_HEX_MAP['transparent']),
    ('silver', COMMON_COLOR_HEX_MAP['silver']),
    ('natural', COMMON_COLOR_HEX_MAP['natural']),
    ('gold', COMMON_COLOR_HEX_MAP['gold']),
    ('black', COMMON_COLOR_HEX_MAP['black']),
    ('white', COMMON_COLOR_HEX_MAP['white']),
    ('yellow', COMMON_COLOR_HEX_MAP['yellow']),
    ('orange', COMMON_COLOR_HEX_MAP['orange']),
    ('green', COMMON_COLOR_HEX_MAP['green']),
    ('lime', COMMON_COLOR_HEX_MAP['lime']),
    ('cyan', COMMON_COLOR_HEX_MAP['cyan']),
    ('blue', COMMON_COLOR_HEX_MAP['blue']),
    ('red', COMMON_COLOR_HEX_MAP['red']),
    ('gray', COMMON_COLOR_HEX_MAP['gray']),
    ('grey', COMMON_COLOR_HEX_MAP['grey']),
    ('dark purple', COMMON_COLOR_HEX_MAP['dark purple']),
    ('purple', COMMON_COLOR_HEX_MAP['purple']),
    ('violet', COMMON_COLOR_HEX_MAP['violet']),
    ('pink', COMMON_COLOR_HEX_MAP['pink']),
    ('brown', COMMON_COLOR_HEX_MAP['brown']),
]
BRAND_COLOR_MAP = {
    'anycubic': {'bg': '#8E24AA', 'border': '#CE93D8'},
    'bambu lab': {'bg': '#2E7D32', 'border': '#66BB6A'},
    'raise3d': {'bg': '#1565C0', 'border': '#64B5F6'},
    'polymaker': {'bg': '#EF6C00', 'border': '#FFB74D'},
    'creality': {'bg': '#C62828', 'border': '#EF9A9A'},
    'esun': {'bg': '#FBC02D', 'border': '#FFF176'},
    'verbatim': {'bg': '#546E7A', 'border': '#90A4AE'},
    'real filaments': {'bg': '#00897B', 'border': '#4DB6AC'},
    'swissmade': {'bg': '#ECEFF1', 'border': '#EF5350'},
}

@st.cache_data(show_spinner=False, ttl=2)
def load_filaments(api_base_url: str) -> tuple[List[Dict[str, Any]], str]:
    """Load filaments from API so dashboard reads and writes stay consistent."""
    try:
        response = requests.get(
            f"{api_base_url}/api/filaments?include_archived=true",
            headers={'Accept': 'application/json'},
            timeout=API_TIMEOUT_SECONDS,
        )
    except requests.RequestException as e:
        return [], f"Dashboard could not reach the host API: {e}"

    try:
        payload = response.json() if response.text else None
    except ValueError:
        payload = None

    if response.status_code >= 400:
        if isinstance(payload, dict):
            error = str(payload.get('error', '') or '').strip()
            error_code = str(payload.get('errorCode', '') or '').strip()
            if error and error_code:
                return [], f"{error} ({error_code})"
            if error:
                return [], error
        return [], f"API error {response.status_code}"

    if not isinstance(payload, list):
        return [], 'Unexpected API payload format (expected list)'

    return payload, ''


@st.cache_data(show_spinner=False, ttl=10)
def get_api_health_status(api_base_url: str) -> tuple[bool, str]:
    """Return lightweight API health for login and offline messaging."""
    try:
        response = requests.get(
            f"{api_base_url}/",
            headers={'Accept': 'application/json'},
            timeout=API_TIMEOUT_SECONDS,
        )
    except requests.RequestException as e:
        return False, f"Dashboard could not reach the host API: {e}"

    if response.status_code != 200:
        return False, f"API health returned HTTP {response.status_code}"

    try:
        payload = response.json() if response.text else {}
    except ValueError:
        return False, 'API health returned invalid JSON'

    if isinstance(payload, dict) and str(payload.get('status', '') or '').lower() == 'ok':
        return True, str(payload.get('message', '') or 'API reachable')

    return False, 'API health returned an unexpected payload'


def _get_http_session() -> requests.Session:
    """Return per-Streamlit-session HTTP client preserving cookies."""
    session_client = st.session_state.get(HTTP_SESSION_KEY)
    if isinstance(session_client, requests.Session):
        return session_client

    session_client = requests.Session()
    st.session_state[HTTP_SESSION_KEY] = session_client
    return session_client


def _reset_http_session() -> None:
    """Drop the current API session so the next auth call starts with fresh cookies."""
    session_client = st.session_state.pop(HTTP_SESSION_KEY, None)
    if isinstance(session_client, requests.Session):
        session_client.close()


def _clear_protected_ui_state() -> None:
    """Clear in-progress protected UI state that should not survive auth expiry."""
    state_prefixes = (
        'editing_',
        'confirm_',
        'pending_',
        'split_preview_',
        'review_note_',
    )
    exact_keys = (
        EXPANDED_GROUP_STATE_KEY,
        EXPANDED_ITEM_STATE_KEY,
        ACTIVE_ACTION_ITEM_STATE_KEY,
        EXPANDED_BUNDLE_GROUPS_STATE_KEY,
        ACTIVE_BUNDLE_GROUP_STATE_KEY,
        ACTIVE_SPOOL_ID_STATE_KEY,
        PENDING_DELETE_SPOOL_ID_STATE_KEY,
        EDITING_SPOOL_ID_STATE_KEY,
        SCROLL_ANCHOR_STATE_KEY,
        LOADER_MESSAGE_KEY,
    )

    for key in list(st.session_state.keys()):
        key_text = str(key)
        if key in exact_keys or key_text.startswith(state_prefixes):
            st.session_state.pop(key, None)


def _clear_auth_notice() -> None:
    """Remove any one-time auth recovery banner."""
    st.session_state.pop(AUTH_NOTICE_MESSAGE_KEY, None)


def _clear_auth_state(
    reason: str | None = None,
    reset_http_session: bool = True,
    clear_protected_state: bool = True,
) -> None:
    """Clear locally cached auth/session state after logout or session expiry."""
    st.session_state.pop(AUTH_USER_KEY, None)
    st.session_state.pop(CSRF_TOKEN_KEY, None)
    st.session_state['main_login_password'] = ''

    if reset_http_session:
        _reset_http_session()
    if clear_protected_state:
        _clear_protected_ui_state()

    if reason == 'session_expired':
        st.session_state[AUTH_NOTICE_MESSAGE_KEY] = SESSION_EXPIRED_MESSAGE
    else:
        _clear_auth_notice()


def _begin_login_interaction() -> None:
    """Clear stale auth recovery banners once the operator starts a new login flow."""
    _clear_auth_notice()


def _begin_login_attempt() -> None:
    """Start a clean login attempt with a fresh API session and no stale CSRF state."""
    _begin_login_interaction()
    st.session_state.pop(AUTH_USER_KEY, None)
    st.session_state.pop(CSRF_TOKEN_KEY, None)
    _reset_http_session()


def _should_reset_for_expired_auth(
    path: str,
    status_code: int,
    error_code: str,
    require_auth: bool,
    require_csrf: bool,
) -> bool:
    """Return whether an API failure means the dashboard auth/session is stale."""
    normalized_path = (path or '').rstrip('/') or '/'
    has_local_auth = bool(st.session_state.get(AUTH_USER_KEY) or st.session_state.get(CSRF_TOKEN_KEY))

    if normalized_path == '/api/auth/login' or error_code == 'invalid_credentials':
        return False

    if error_code == 'invalid_csrf_token':
        return True

    if require_auth or require_csrf:
        return status_code == 401 or error_code == 'auth_required'

    if normalized_path == '/api/auth/me' and has_local_auth:
        return status_code == 401 or error_code == 'auth_required'

    return False


def _friendly_api_error(
    status_code: int,
    response_data: Dict[str, Any],
    auth_recovery: bool = False,
) -> str:
    """Translate API failures into operator-facing dashboard messages."""
    error = str(response_data.get('error', '') or '').strip()
    error_code = str(response_data.get('errorCode', '') or '').strip()

    if auth_recovery or error_code == 'invalid_csrf_token':
        return SESSION_EXPIRED_MESSAGE

    if error_code == 'invalid_credentials':
        return error or 'Invalid username or password'

    if status_code == 403 and error_code == 'admin_role_required':
        return 'This action requires an admin account.'

    if error_code == 'auth_required':
        return 'Please sign in to continue.'

    if status_code == 503 and error_code == 'maintenance_mode_enabled':
        return 'The inventory API is temporarily in maintenance mode.'

    if error:
        return error
    if error_code:
        return f"API error {status_code} ({error_code})"
    return f"API error {status_code}"


def _attempt_login(username: str, password: str) -> tuple[bool, str]:
    """Authenticate a dashboard user and hydrate local session state."""
    _begin_login_attempt()
    success, error, data = _api_call(
        'POST',
        '/api/auth/login',
        payload={'username': username, 'password': password},
    )
    if not success:
        return False, error

    user = data.get('user') if isinstance(data, dict) else None
    if not isinstance(user, dict):
        return False, 'Login failed: invalid response from the host API.'

    st.session_state[AUTH_USER_KEY] = user
    st.session_state[CSRF_TOKEN_KEY] = str(data.get('csrfToken', '') or '')
    _clear_auth_notice()
    queue_loader_message('Signing in...')
    return True, ''


def _render_login_gate(api_base_url: str) -> None:
    """Render the main login screen shown before dashboard access."""
    api_ok, api_detail = get_api_health_status(api_base_url)
    st.markdown(
        """
        <div class="auth-gate">
            <p class="auth-gate-eyebrow">LAN Dashboard Access</p>
            <h2>Sign in to access inventory and workflow tools</h2>
            <p>
                This Streamlit dashboard is the LAN entry point. It talks to the Flask API locally on the host PC,
                so other laptops only need the dashboard URL and a valid account.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    info_col, login_col = st.columns([1.35, 1], gap='large')

    with info_col:
        chip_class = 'status-chip status-chip-online' if api_ok else 'status-chip status-chip-offline'
        chip_label = 'Host API reachable' if api_ok else 'Host API unavailable'
        st.markdown(f'<div class="{chip_class}">{chip_label}</div>', unsafe_allow_html=True)

        if api_ok:
            st.caption(f"Dashboard relay target: {api_base_url}")
            st.info(api_detail)
        else:
            st.error('The dashboard cannot reach the local API on the host PC.')
            st.code(api_base_url)
            st.caption(
                'On the host PC, run start_host_services.bat. On a LAN laptop, keep using the dashboard URL; '
                'the Flask API should stay local to the host.'
            )

        st.markdown('**After sign-in**')
        st.markdown(
            '- View live inventory and stock levels\n'
            '- Add new filament stock\n'
            '- Submit approval requests for sensitive changes\n'
            '- Use admin tools when your role allows it'
        )

    with login_col:
        with st.container(border=True):
            st.subheader('Account Login')
            st.caption('Use an operator or admin account provisioned on the host PC.')
            auth_notice = str(st.session_state.get(AUTH_NOTICE_MESSAGE_KEY, '') or '').strip()
            if auth_notice:
                st.warning(auth_notice)

            username = st.text_input(
                'Username',
                key='main_login_username',
                on_change=_begin_login_interaction,
            )
            password = st.text_input(
                'Password',
                type='password',
                key='main_login_password',
                on_change=_begin_login_interaction,
            )
            submitted = st.button('Sign in', key='main_login_submit', disabled=not api_ok)
            if submitted:
                success, error = _attempt_login(username, password)
                if success:
                    st.rerun()
                st.error(f'❌ {error}')

            if not api_ok:
                st.caption('Sign-in is disabled until the dashboard can reach the local host API.')


def _render_user_mode_banner() -> None:
    """Show a concise role banner so operators understand what actions do."""
    if _is_admin_user():
        st.success('Admin mode: request review and user management are available near the top of the page.')
        return

    st.info(
        'User mode: adding stock saves directly. Quantity, archive, finish, and delete actions create approval '
        'requests for an admin.'
    )


def _api_call(
    method: str,
    path: str,
    payload: Dict[str, Any] | None = None,
    require_auth: bool = False,
    require_csrf: bool = False,
) -> tuple[bool, str, Dict[str, Any]]:
    """Call Flask API endpoints using session cookies and optional CSRF token."""
    if require_auth and not st.session_state.get(AUTH_USER_KEY):
        return False, "Please login first", {}

    headers: Dict[str, str] = {'Accept': 'application/json'}
    if payload is not None:
        headers['Content-Type'] = 'application/json'

    if require_csrf:
        csrf_token = str(st.session_state.get(CSRF_TOKEN_KEY, '') or '').strip()
        if not csrf_token:
            return False, "Missing CSRF token. Please log in again.", {}
        headers['X-CSRF-Token'] = csrf_token

    try:
        response = _get_http_session().request(
            method=method,
            url=f"{API_BASE_URL}{path}",
            json=payload,
            headers=headers,
            timeout=API_TIMEOUT_SECONDS,
        )
    except requests.RequestException as e:
        return False, f"Dashboard could not reach the host API at {API_BASE_URL}: {e}", {}

    try:
        response_data = response.json() if response.text else {}
    except ValueError:
        response_data = {}

    if response.status_code >= 400:
        error_code = str(response_data.get('errorCode', '') or '') if isinstance(response_data, dict) else ''
        auth_recovery = _should_reset_for_expired_auth(
            path=path,
            status_code=response.status_code,
            error_code=error_code,
            require_auth=require_auth,
            require_csrf=require_csrf,
        )
        if auth_recovery:
            _clear_auth_state(reason='session_expired')
            st.rerun()

        friendly = _friendly_api_error(
            response.status_code,
            response_data if isinstance(response_data, dict) else {},
            auth_recovery=auth_recovery,
        )
        return False, friendly, {}

    return True, '', response_data if isinstance(response_data, dict) else {}


def _bootstrap_auth_state() -> None:
    """Hydrate local auth state from server session once per Streamlit session."""
    if st.session_state.get(AUTH_BOOTSTRAPPED_KEY):
        return

    st.session_state[AUTH_BOOTSTRAPPED_KEY] = True
    success, _, data = _api_call('GET', '/api/auth/me')
    if not success:
        _clear_auth_state(reset_http_session=False, clear_protected_state=False)
        return

    user = data.get('user') if isinstance(data, dict) else None
    if isinstance(user, dict):
        st.session_state[AUTH_USER_KEY] = user
        st.session_state[CSRF_TOKEN_KEY] = str(data.get('csrfToken', '') or '')


def _current_user() -> Dict[str, Any]:
    """Return current user dict from local session state."""
    user = st.session_state.get(AUTH_USER_KEY)
    return user if isinstance(user, dict) else {}


def _is_logged_in() -> bool:
    return bool(_current_user())


def _is_admin_user() -> bool:
    return str(_current_user().get('role', '')).lower() == 'admin'


def _render_auth_sidebar() -> None:
    """Render login/logout controls in the sidebar."""
    st.sidebar.header("🔐 Account")

    if not _is_logged_in():
        st.sidebar.info('Sign in from the main panel to unlock inventory access.')
        return

    user = _current_user()
    st.sidebar.success(f"{user.get('username', '')} ({user.get('role', 'user')})")
    if user.get('usingDefaultCredentials'):
        st.sidebar.warning(
            "⚠️ You are using default credentials. "
            "Please ask your admin to update your password."
        )
    if _is_admin_user():
        st.sidebar.info("Admin tools are shown near the top of the page.")
    if st.sidebar.button("Logout", key="logout_button"):
        _api_call('POST', '/api/auth/logout', require_auth=True, require_csrf=True)
        _clear_auth_state()
        st.rerun()


def _propose_change(
    action: str,
    filament_id: str,
    extra_payload: Dict[str, Any] | None = None,
) -> tuple[bool, str, Dict[str, Any]]:
    """Submit a sensitive inventory action for admin approval."""
    proposal: Dict[str, Any] = {
        'action': action,
        'filamentId': filament_id,
    }
    if extra_payload:
        proposal.update(extra_payload)

    return _api_call(
        'POST',
        '/api/requests',
        payload=proposal,
        require_auth=True,
        require_csrf=True,
    )


def _api_mutation(
    method: str,
    path: str,
    payload: Dict[str, Any] | None = None,
) -> tuple[bool, str, Dict[str, Any]]:
    """Perform direct non-sensitive mutation for authenticated users."""
    return _api_call(
        method,
        path,
        payload=payload,
        require_auth=True,
        require_csrf=True,
    )


def _load_change_requests(status: str = 'pending') -> tuple[List[Dict[str, Any]], str]:
    """Load change requests for current user or admin review."""
    base_path = '/api/admin/requests' if _is_admin_user() else '/api/requests'
    success, error, data = _api_call('GET', f"{base_path}?status={status}", require_auth=True)
    if not success:
        return [], error

    rows = data.get('requests') if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return [], 'Unexpected API payload format (expected requests list)'

    clean_rows: List[Dict[str, Any]] = []
    for row in rows:
        if isinstance(row, dict):
            clean_rows.append(row)
    return clean_rows, ''


def _render_admin_review_panel() -> None:
    """Render admin-only pending request approval UI."""
    if not _is_admin_user():
        return

    st.header("🛡️ Admin Review")
    pending_requests, error = _load_change_requests('pending')
    if error:
        st.error(f"❌ Unable to load pending requests: {error}")
        return

    if not pending_requests:
        st.success("No pending requests")
        return

    st.caption(f"Pending requests: {len(pending_requests)}")
    for row in pending_requests:
        request_id = str(row.get('id', '') or '')
        if not request_id:
            continue

        action = str(row.get('action', '') or '')
        requester = str(row.get('requester', '') or '')
        target_item = str(row.get('targetItem', '') or '')
        requested_at = str(row.get('requestedAt', '') or '')

        with st.expander(f"{action} • {target_item} • by {requester}"):
            st.write(f"**Requested at:** {requested_at}")
            st.write(f"**Reason:** {row.get('reason', '') or 'N/A'}")
            st.write("**Old value:**")
            st.json(row.get('oldValue', {}))
            st.write("**New value:**")
            st.json(row.get('newValue', {}))

            note = st.text_input("Review note (optional)", key=f"review_note_{request_id}")
            approve_col, reject_col = st.columns(2)

            with approve_col:
                if st.button("✅ Approve", key=f"approve_{request_id}"):
                    success, approve_error, _ = _api_call(
                        'POST',
                        f"/api/admin/requests/{request_id}/approve",
                        payload={'reviewNote': note},
                        require_auth=True,
                        require_csrf=True,
                    )
                    if success:
                        rerun_with_loader("Applying approved request...", clear_cache=True)
                    else:
                        st.error(f"❌ {approve_error}")

            with reject_col:
                if st.button("❌ Reject", key=f"reject_{request_id}"):
                    success, reject_error, _ = _api_call(
                        'POST',
                        f"/api/admin/requests/{request_id}/reject",
                        payload={'reviewNote': note},
                        require_auth=True,
                        require_csrf=True,
                    )
                    if success:
                        rerun_with_loader("Refreshing queue...", clear_cache=True)
                    else:
                        st.error(f"❌ {reject_error}")


def _render_admin_user_panel() -> None:
    """Render admin-only user management UI."""
    if not _is_admin_user():
        return

    st.header("👥 User Management")

    # ---- Load users ----
    success, error, data = _api_call('GET', '/api/admin/users', require_auth=True)
    if not success:
        st.error(f"❌ Unable to load users: {error}")
        return

    users: List[Dict[str, Any]] = data.get('users', []) if isinstance(data, dict) else []

    # ---- Create new user form ----
    with st.expander("➕ Create new user", expanded=False):
        with st.form("create_user_form"):
            new_username = st.text_input("Username")
            new_password = st.text_input("Password", type="password")
            new_role = st.selectbox("Role", ["user", "admin"])
            submitted = st.form_submit_button("Create user")

        if submitted:
            ok, err, _ = _api_call(
                'POST',
                '/api/admin/users',
                payload={'username': new_username, 'password': new_password, 'role': new_role},
                require_auth=True,
                require_csrf=True,
            )
            if ok:
                st.success(f"✅ User '{new_username}' created")
                st.rerun()
            else:
                st.error(f"❌ {err}")

    # ---- User list ----
    if not users:
        st.info("No users found.")
        return

    st.caption(f"{len(users)} account(s)")
    for u in users:
        uid = str(u.get('id', '') or '')
        uname = str(u.get('username', '') or '')
        role = str(u.get('role', 'user') or 'user')
        active = bool(u.get('active', True))
        created = str(u.get('createdAt', '') or '')[:10]
        status_icon = '🟢' if active else '🔴'
        default_flag = ' ⚠️ default' if u.get('usingDefaultCredentials') else ''

        with st.expander(f"{status_icon} {uname} ({role}){default_flag} — created {created}"):
            col_pw, col_toggle = st.columns(2)

            # Reset password
            with col_pw:
                new_pw = st.text_input("New password", type="password", key=f"pw_{uid}")
                if st.button("🔑 Reset password", key=f"reset_pw_{uid}"):
                    ok, err, _ = _api_call(
                        'POST',
                        f"/api/admin/users/{uid}/password",
                        payload={'newPassword': new_pw},
                        require_auth=True,
                        require_csrf=True,
                    )
                    if ok:
                        st.success("✅ Password updated")
                    else:
                        st.error(f"❌ {err}")

            # Activate / Deactivate
            with col_toggle:
                current_user_id = str(_current_user().get('id', '') or '')
                if uid == current_user_id:
                    st.caption("(your account)")
                elif active:
                    if st.button("🚫 Deactivate", key=f"deactivate_{uid}"):
                        ok, err, _ = _api_call(
                            'POST', f"/api/admin/users/{uid}/deactivate",
                            require_auth=True, require_csrf=True,
                        )
                        if ok:
                            st.success(f"✅ {uname} deactivated")
                            st.rerun()
                        else:
                            st.error(f"❌ {err}")
                else:
                    if st.button("✅ Activate", key=f"activate_{uid}"):
                        ok, err, _ = _api_call(
                            'POST', f"/api/admin/users/{uid}/activate",
                            require_auth=True, require_csrf=True,
                        )
                        if ok:
                            st.success(f"✅ {uname} activated")
                            st.rerun()
                        else:
                            st.error(f"❌ {err}")

def calculate_stats(filaments: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Calculate inventory statistics"""
    if not filaments:
        return {
            'total_spools': 0,
            'total_weight': 0,
            'remaining_weight': 0,
            'total_value': 0,
            'low_stock_count': 0
        }
    
    total_weight = sum(f.get('weight') or 0 for f in filaments)
    remaining_weight = sum(f.get('remainingWeight') or 0 for f in filaments)

    total_value = 0
    low_stock = 0
    for filament in filaments:
        weight = filament.get('weight') or 0
        remaining = filament.get('remainingWeight') or 0
        if weight > 0:
            total_value += (filament.get('cost', 0) or 0) * (remaining / weight)
            if (remaining / weight) < 0.2:
                low_stock += 1
    
    return {
        'total_spools': len(filaments),
        'total_weight': total_weight,
        'remaining_weight': remaining_weight,
        'total_value': total_value,
        'low_stock_count': low_stock
    }

def used_weight(filament: Dict[str, Any]) -> float:
    """Calculate weight used from a filament."""
    weight = filament.get('weight') or 0
    remaining = filament.get('remainingWeight') or 0
    return max(weight - remaining, 0)


def unique_normalized_values(values: Iterable[Any]) -> List[str]:
    """Return case-insensitive unique display values while preserving input order."""
    unique_values: List[str] = []
    seen: set[str] = set()

    for value in values:
        text = str(value or '').strip()
        if not text:
            continue

        marker = text.casefold()
        if marker in seen:
            continue

        seen.add(marker)
        unique_values.append(text)

    return unique_values


def split_multi_value_field(value: Any) -> List[str]:
    """Split comma-separated text or list input into unique trimmed values."""
    if isinstance(value, list):
        return unique_normalized_values(value)
    return unique_normalized_values(str(value or '').split(','))


def value_count_label(values: List[str], singular: str) -> str:
    """Return a singular/plural count label for multi-value bundle fields."""
    count = len(values)
    return f"{count} {singular}{'' if count == 1 else 's'}"


def group_unique_colors(filaments: List[Dict[str, Any]]) -> List[str]:
    """Flatten and de-duplicate all colors represented by a material group."""
    return unique_normalized_values(
        color
        for filament in filaments
        for color in filament_colors(filament)
    )


def distribute_total(total: float, count: int, precision: int = 3) -> List[float]:
    """Split a total into stable rounded pieces while preserving the total."""
    if count <= 0:
        return []

    scale = 10 ** precision
    total_units = int(round(float(total or 0) * scale))
    base_units, remainder = divmod(total_units, count)
    return [
        (base_units + (1 if index < remainder else 0)) / scale
        for index in range(count)
    ]


def build_split_preview_rows(filament: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build the editable preview rows for one multi-color filament record."""
    colors = filament_colors(filament)
    if len(colors) <= 1:
        return []

    brands = filament_brands(filament)
    brand_values = brands if len(brands) == len(colors) else [filament_brand_label(filament)] * len(colors)
    weights = distribute_total(float(filament.get('weight', 0) or 0), len(colors), precision=3)
    remaining_weights = distribute_total(float(filament.get('remainingWeight', 0) or 0), len(colors), precision=3)
    costs = distribute_total(float(filament.get('cost', 0) or 0), len(colors), precision=2)

    rows: List[Dict[str, Any]] = []
    for index, color in enumerate(colors):
        rows.append(
            {
                'color': color,
                'brand': brand_values[index] if index < len(brand_values) else filament_brand_label(filament),
                'material': str(filament.get('material', '') or ''),
                'weight': weights[index],
                'remainingWeight': remaining_weights[index],
                'diameter': float(filament.get('diameter', 1.75) or 1.75),
                'cost': costs[index],
                'notes': str(filament.get('notes', '') or ''),
            }
        )

    return rows


def split_preview_totals(rows: Iterable[Dict[str, Any]]) -> Dict[str, float]:
    """Return summed numeric totals for the current split preview rows."""
    total_weight = 0.0
    total_remaining = 0.0
    total_cost = 0.0
    for row in rows:
        try:
            total_weight += float(row.get('weight', 0) or 0)
            total_remaining += float(row.get('remainingWeight', 0) or 0)
            total_cost += float(row.get('cost', 0) or 0)
        except (TypeError, ValueError):
            continue

    return {
        'weight': total_weight,
        'remainingWeight': total_remaining,
        'cost': total_cost,
    }


def validate_split_preview_rows(filament: Dict[str, Any], rows: Iterable[Dict[str, Any]]) -> List[str]:
    """Validate the current split preview rows before allowing confirmation."""
    errors: List[str] = []
    preview_rows = list(rows)
    expected_colors = {color.casefold(): color for color in filament_colors(filament)}
    if len(preview_rows) != len(expected_colors):
        errors.append('Split preview rows must match the number of unique colors in the source record.')

    seen_colors: set[str] = set()
    for row in preview_rows:
        colors = split_multi_value_field(row.get('color'))
        if len(colors) != 1:
            errors.append('Each split row must contain exactly one color.')
            continue

        color_key = colors[0].casefold()
        if color_key not in expected_colors:
            errors.append('Split preview colors must match the original record colors.')
        elif color_key in seen_colors:
            errors.append('Split preview colors must be unique.')
        seen_colors.add(color_key)

        try:
            weight = float(row.get('weight', 0) or 0)
            remaining_weight = float(row.get('remainingWeight', 0) or 0)
        except (TypeError, ValueError):
            errors.append('Preview weights must be numeric.')
            continue

        if weight < 0:
            errors.append('Original Weight (g) cannot be negative.')
        if remaining_weight < 0:
            errors.append('Remaining Weight (g) cannot be negative.')
        if remaining_weight - weight > 1e-9:
            errors.append('Remaining Weight (g) cannot exceed Original Weight (g).')

    if seen_colors != set(expected_colors):
        errors.append('Split preview must cover each original color exactly once.')

    totals = split_preview_totals(preview_rows)
    original_weight = float(filament.get('weight', 0) or 0)
    original_remaining = float(filament.get('remainingWeight', 0) or 0)
    original_cost = float(filament.get('cost', 0) or 0)

    if abs(totals['weight'] - original_weight) > SPLIT_TOTAL_TOLERANCE:
        errors.append('Split Original Weight totals must equal the original total weight.')
    if abs(totals['remainingWeight'] - original_remaining) > SPLIT_TOTAL_TOLERANCE:
        errors.append('Split Remaining Weight totals must equal the original remaining total.')
    if abs(totals['cost'] - original_cost) > SPLIT_TOTAL_TOLERANCE:
        errors.append('Split Cost totals must equal the original total cost.')

    return unique_normalized_values(errors)


def clear_split_preview_state(filament_id: str) -> None:
    """Drop split-preview session state for one row."""
    st.session_state.pop(f'split_preview_open_{filament_id}', None)
    st.session_state.pop(f'split_preview_rows_{filament_id}', None)


def normalize_color_name(color_name: Any) -> str:
    """Normalize freeform color names for stable matching."""
    return ' '.join(
        str(color_name or '').replace('-', ' ').replace('_', ' ').split()
    ).casefold()


def _sanitize_hex_color(hex_color: str) -> str:
    """Return a safe hex color literal or a neutral fallback."""
    candidate = str(hex_color or '').strip()
    if SAFE_HEX_COLOR_RE.fullmatch(candidate):
        return candidate
    return UNKNOWN_COLOR_HEX


def _strip_parse_modifiers(color_part: str) -> str:
    """Remove non-color finish modifiers when a real color token remains."""
    normalized_words = normalize_color_name(color_part).split()
    filtered_words = [
        word for word in normalized_words
        if word not in COLOR_PARSE_MODIFIERS
    ]
    if filtered_words:
        return ' '.join(filtered_words)
    return ' '.join(normalized_words)


def parse_color_parts(color_label: Any) -> Dict[str, Any]:
    """Split slash-separated filament labels into style-safe color parts."""
    original_label = str(color_label or '').strip()
    normalized_label = normalize_color_name(original_label)
    is_silk = 'silk' in normalized_label.split()
    raw_parts = [part.strip() for part in original_label.split('/') if part.strip()]

    if len(raw_parts) <= 1:
        return {
            'display_label': original_label,
            'is_multi': False,
            'is_silk': is_silk,
            'parts': [original_label] if original_label else [],
        }

    parsed_parts = []
    for raw_part in raw_parts:
        parsed_part = _strip_parse_modifiers(raw_part)
        parsed_parts.append(parsed_part or normalize_color_name(raw_part) or raw_part)

    return {
        'display_label': original_label,
        'is_multi': True,
        'is_silk': is_silk,
        'parts': parsed_parts,
    }


def color_part_to_hex(color_part: Any) -> str:
    """Resolve one parsed color segment to a safe display hex value."""
    normalized_name = normalize_color_name(color_part)
    if not normalized_name:
        return UNKNOWN_COLOR_HEX

    if normalized_name in COMMON_COLOR_HEX_MAP:
        return _sanitize_hex_color(COMMON_COLOR_HEX_MAP[normalized_name])

    tokens = set(normalized_name.split())
    token_aliases = (
        ({'green', 'luminous'}, COMMON_COLOR_HEX_MAP['green luminous']),
        ({'orange', 'luminous'}, COMMON_COLOR_HEX_MAP['orange luminous']),
        ({'red', 'luminous'}, COMMON_COLOR_HEX_MAP['red luminous']),
        ({'light', 'green'}, COMMON_COLOR_HEX_MAP['light green']),
        ({'dark', 'purple'}, COMMON_COLOR_HEX_MAP['dark purple']),
        ({'silk', 'blue'}, COMMON_COLOR_HEX_MAP['silk blue']),
    )
    for required_tokens, hex_color in token_aliases:
        if required_tokens.issubset(tokens):
            return _sanitize_hex_color(hex_color)

    for fragment, hex_color in COLOR_NAME_FALLBACKS:
        if fragment in normalized_name:
            return _sanitize_hex_color(hex_color)

    return UNKNOWN_COLOR_HEX


def color_name_to_hex(color_name: Any) -> str:
    """Map a filament color label to a practical display hex value."""
    return color_part_to_hex(color_name)


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert a hex color to RGB with a neutral fallback on invalid input."""
    raw_value = str(hex_color or '').strip().lstrip('#')
    if len(raw_value) == 3:
        raw_value = ''.join(channel * 2 for channel in raw_value)

    if len(raw_value) != 6:
        raw_value = UNKNOWN_COLOR_HEX.lstrip('#')

    try:
        return (
            int(raw_value[0:2], 16),
            int(raw_value[2:4], 16),
            int(raw_value[4:6], 16),
        )
    except ValueError:
        fallback = UNKNOWN_COLOR_HEX.lstrip('#')
        return (
            int(fallback[0:2], 16),
            int(fallback[2:4], 16),
            int(fallback[4:6], 16),
        )


def _relative_luminance(hex_color: str) -> float:
    """Calculate WCAG relative luminance for a hex color."""
    red, green, blue = _hex_to_rgb(hex_color)

    def linearize(channel: int) -> float:
        normalized = channel / 255
        if normalized <= 0.03928:
            return normalized / 12.92
        return ((normalized + 0.055) / 1.055) ** 2.4

    return (
        0.2126 * linearize(red)
        + 0.7152 * linearize(green)
        + 0.0722 * linearize(blue)
    )


def readable_text_color(background_hex: str) -> str:
    """Choose black or white text based on the stronger contrast ratio."""
    luminance = _relative_luminance(background_hex)
    contrast_with_black = (luminance + 0.05) / 0.05
    contrast_with_white = 1.05 / (luminance + 0.05)
    return '#111111' if contrast_with_black >= contrast_with_white else '#FFFFFF'


def _average_hex_color(hex_colors: List[str]) -> str:
    """Blend one or more hex colors into an average color for contrast checks."""
    safe_hex_colors = [_sanitize_hex_color(color) for color in hex_colors] or [UNKNOWN_COLOR_HEX]
    red = round(sum(_hex_to_rgb(color)[0] for color in safe_hex_colors) / len(safe_hex_colors))
    green = round(sum(_hex_to_rgb(color)[1] for color in safe_hex_colors) / len(safe_hex_colors))
    blue = round(sum(_hex_to_rgb(color)[2] for color in safe_hex_colors) / len(safe_hex_colors))
    return f'#{red:02X}{green:02X}{blue:02X}'


def _format_gradient_stop(percentage: float) -> str:
    """Format a gradient stop percentage without noisy trailing zeroes."""
    return f'{percentage:.2f}'.rstrip('0').rstrip('.')


def build_split_gradient(hex_colors: List[str], is_silk: bool = False) -> str:
    """Build a hard-split linear gradient for one or more safe chip colors."""
    safe_hex_colors = [_sanitize_hex_color(color) for color in hex_colors] or [UNKNOWN_COLOR_HEX]
    segment_count = len(safe_hex_colors)
    stops: List[str] = []

    for index, color in enumerate(safe_hex_colors):
        start = _format_gradient_stop((index * 100) / segment_count)
        end = _format_gradient_stop(((index + 1) * 100) / segment_count)
        stops.append(f'{color} {start}%')
        stops.append(f'{color} {end}%')

    base_gradient = f'linear-gradient(90deg, {", ".join(stops)})'
    if not is_silk:
        return base_gradient

    silk_overlay = (
        'linear-gradient(120deg, '
        'rgba(255, 255, 255, 0.24) 0%, '
        'rgba(255, 255, 255, 0.10) 18%, '
        'rgba(255, 255, 255, 0) 42%, '
        'rgba(255, 255, 255, 0.14) 68%, '
        'rgba(255, 255, 255, 0) 100%)'
    )
    return f'{silk_overlay}, {base_gradient}'


def get_chip_text_style(hex_colors: List[str]) -> Dict[str, str]:
    """Choose readable text styling for single- and multi-color chips."""
    safe_hex_colors = [_sanitize_hex_color(color) for color in hex_colors] or [UNKNOWN_COLOR_HEX]
    if len(safe_hex_colors) == 1:
        return {
            'color': readable_text_color(safe_hex_colors[0]),
            'text_shadow': 'none',
        }

    luminances = [_relative_luminance(color) for color in safe_hex_colors]
    min_luminance = min(luminances)
    max_luminance = max(luminances)
    avg_luminance = sum(luminances) / len(luminances)

    if min_luminance >= 0.62 and avg_luminance >= 0.7:
        return {
            'color': '#111111',
            'text_shadow': 'none',
        }

    if (max_luminance - min_luminance) >= 0.18 or min_luminance <= 0.42:
        return {
            'color': '#FFFFFF',
            'text_shadow': '0 1px 2px rgba(0, 0, 0, 0.75)',
        }

    text_hex = readable_text_color(_average_hex_color(safe_hex_colors))
    return {
        'color': text_hex,
        'text_shadow': '0 1px 2px rgba(0, 0, 0, 0.75)' if text_hex == '#FFFFFF' else 'none',
    }


def get_color_style(color_name: Any) -> Dict[str, str]:
    """Return safe chip colors for one filament color label."""
    parsed_color = parse_color_parts(color_name)
    if parsed_color['is_multi']:
        hex_colors = [color_part_to_hex(part) for part in parsed_color['parts']]
        text_style = get_chip_text_style(hex_colors)
        luminances = [_relative_luminance(color) for color in hex_colors]
        avg_luminance = sum(luminances) / len(luminances)
        min_luminance = min(luminances)

        if min_luminance >= 0.62 and avg_luminance >= 0.7:
            border_color = '#B8C4CA'
        elif avg_luminance <= 0.22:
            border_color = 'rgba(255, 255, 255, 0.18)'
        else:
            border_color = 'rgba(17, 17, 17, 0.18)'

        if parsed_color['is_silk']:
            border_color = 'rgba(255, 255, 255, 0.36)' if avg_luminance <= 0.7 else '#C8D3D8'

        return {
            'background': build_split_gradient(hex_colors, is_silk=parsed_color['is_silk']),
            'text': text_style['color'],
            'border': border_color,
            'text_shadow': text_style['text_shadow'],
            'box_shadow': (
                'inset 0 1px 0 rgba(255, 255, 255, 0.24), '
                'inset 0 -1px 0 rgba(17, 17, 17, 0.08)'
                if parsed_color['is_silk']
                else 'none'
            ),
        }

    background_hex = color_name_to_hex(color_name)
    text_hex = readable_text_color(background_hex)
    luminance = _relative_luminance(background_hex)

    if luminance >= 0.62:
        border_color = '#B8C4CA'
    elif luminance <= 0.18:
        border_color = 'rgba(255, 255, 255, 0.14)'
    else:
        border_color = 'rgba(17, 17, 17, 0.12)'

    return {
        'background': background_hex,
        'text': text_hex,
        'border': border_color,
        'text_shadow': 'none',
        'box_shadow': 'none',
    }


def sanitize_html_label(value: Any) -> str:
    """Return one escaped chip label for safe inline HTML rendering."""
    return html.escape(str(value or '').strip())


def render_color_chip(color_name: Any) -> str:
    """Render one escaped HTML chip styled to match the color label."""
    display_name = str(color_name or '').strip()
    style = get_color_style(display_name)
    return (
        '<span class="value-chip color-chip" '
        f'style="background: {style["background"]}; '
        f'color: {style["text"]}; '
        f'border: 1px solid {style["border"]}; '
        f'text-shadow: {style["text_shadow"]}; '
        f'box-shadow: {style["box_shadow"]};">'
        f'{sanitize_html_label(display_name)}'
        '</span>'
    )


def normalize_brand_name(brand_name: Any) -> str:
    """Normalize a brand label for stable chip styling."""
    return normalize_group_value(brand_name)


def _rgb_to_hex(red: int, green: int, blue: int) -> str:
    """Convert integer RGB channels to a safe uppercase hex color."""
    return f'#{red:02X}{green:02X}{blue:02X}'


def _blend_hex_colors(base_hex: str, mix_hex: str, mix_ratio: float) -> str:
    """Blend two hex colors into one safe border shade."""
    safe_base_hex = _sanitize_hex_color(base_hex)
    safe_mix_hex = _sanitize_hex_color(mix_hex)
    ratio = min(max(float(mix_ratio), 0.0), 1.0)

    base_red, base_green, base_blue = _hex_to_rgb(safe_base_hex)
    mix_red, mix_green, mix_blue = _hex_to_rgb(safe_mix_hex)
    return _rgb_to_hex(
        round(base_red * (1 - ratio) + mix_red * ratio),
        round(base_green * (1 - ratio) + mix_green * ratio),
        round(base_blue * (1 - ratio) + mix_blue * ratio),
    )


def _generated_brand_background(normalized_brand: str) -> str:
    """Create a deterministic safe fallback color for unknown brands."""
    if not normalized_brand:
        return '#CFD8DC'

    digest = hashlib.sha1(normalized_brand.encode('utf-8')).digest()
    hue = digest[0] / 255
    saturation = 0.42 + (digest[1] / 255) * 0.24
    lightness = 0.42 + (digest[2] / 255) * 0.14
    red, green, blue = colorsys.hls_to_rgb(hue, lightness, saturation)
    return _rgb_to_hex(
        round(red * 255),
        round(green * 255),
        round(blue * 255),
    )


def get_brand_chip_style(brand_name: Any) -> Dict[str, str]:
    """Return consistent brand chip colors with safe fallback generation."""
    normalized_brand = normalize_brand_name(brand_name)

    if normalized_brand in BRAND_COLOR_MAP:
        background_hex = _sanitize_hex_color(BRAND_COLOR_MAP[normalized_brand]['bg'])
        border_hex = _sanitize_hex_color(BRAND_COLOR_MAP[normalized_brand]['border'])
    elif normalized_brand:
        background_hex = _generated_brand_background(normalized_brand)
        text_hex = readable_text_color(background_hex)
        border_hex = _blend_hex_colors(
            background_hex,
            '#FFFFFF' if text_hex == '#FFFFFF' else '#111111',
            0.28 if text_hex == '#FFFFFF' else 0.16,
        )
    else:
        background_hex = '#CFD8DC'
        border_hex = '#B0BEC5'

    return {
        'background': background_hex,
        'text': readable_text_color(background_hex),
        'border': border_hex,
    }


def render_brand_chip(brand_name: Any) -> str:
    """Render one escaped HTML chip styled consistently for the brand."""
    display_name = str(brand_name or '').strip()
    style = get_brand_chip_style(display_name)
    return (
        '<span class="value-chip brand-chip" '
        f'style="background-color: {style["background"]}; '
        f'color: {style["text"]}; '
        f'border: 1px solid {style["border"]};">'
        f'{sanitize_html_label(display_name)}'
        '</span>'
    )


def render_neutral_chip(value: Any) -> str:
    """Render one escaped neutral chip for non-color labels."""
    return f'<span class="value-chip">{sanitize_html_label(value)}</span>'


def render_split_preview(
    filament: Dict[str, Any],
    bundle_group_id: str | None = None,
) -> None:
    """Render the safe split workflow for one true multi-color filament row."""
    colors = filament_colors(filament)
    if len(colors) <= 1:
        return

    filament_id = str(filament.get('id', '') or '')
    group_id = inventory_material_group_id_for_filament(filament)
    bundle_group_id = bundle_group_id or inventory_group_id_for_filament(filament)
    open_key = f'split_preview_open_{filament_id}'
    rows_key = f'split_preview_rows_{filament_id}'

    if not _is_logged_in():
        st.caption('Login to review a bundled-color split preview.')
        return

    if not st.session_state.get(open_key):
        if st.button('🧩 Split into individual color entries', key=f'open_split_preview_{filament_id}'):
            st.session_state[rows_key] = build_split_preview_rows(filament)
            st.session_state[open_key] = True
            rerun_preserving_inventory_view(
                group_id=group_id,
                bundle_group_id=bundle_group_id,
                item_id=filament_id,
            )
        if not _is_admin_user():
            st.caption('An admin account is required to apply a bundled-color split.')
        return

    preview_rows = st.session_state.get(rows_key)
    if not isinstance(preview_rows, list) or not preview_rows:
        preview_rows = build_split_preview_rows(filament)

    st.warning('Weights were estimated equally. Adjust each color before confirming if needed.')
    st.caption('The original bundled record will be backed up, archived, and replaced only after all split rows validate successfully.')

    edited_frame = st.data_editor(
        pd.DataFrame(preview_rows),
        key=f'split_preview_editor_{filament_id}',
        hide_index=True,
        use_container_width=True,
        disabled=['color', 'brand', 'material', 'diameter', 'cost', 'notes'],
        column_config={
            'color': st.column_config.TextColumn('Color'),
            'brand': st.column_config.TextColumn('Brand'),
            'material': st.column_config.TextColumn('Material'),
            'weight': st.column_config.NumberColumn('Original Weight (g)', min_value=0.0, format='%.3f'),
            'remainingWeight': st.column_config.NumberColumn('Remaining Weight (g)', min_value=0.0, format='%.3f'),
            'diameter': st.column_config.NumberColumn('Diameter', format='%.2f'),
            'cost': st.column_config.NumberColumn('Cost ($)', format='%.2f'),
            'notes': st.column_config.TextColumn('Notes'),
        },
    )
    raw_rows = edited_frame.to_dict('records') if isinstance(edited_frame, pd.DataFrame) else preview_rows
    edited_rows: List[Dict[str, Any]] = [
        {str(key): value for key, value in dict(row).items()}
        for row in raw_rows
    ]
    st.session_state[rows_key] = edited_rows

    totals = split_preview_totals(edited_rows)
    original_weight = float(filament.get('weight', 0) or 0)
    original_remaining = float(filament.get('remainingWeight', 0) or 0)
    original_cost = float(filament.get('cost', 0) or 0)
    total_col1, total_col2, total_col3 = st.columns(3)
    with total_col1:
        st.metric('Original Weight Total', f"{totals['weight']:.3f}g", delta=f"target {original_weight:.3f}g")
    with total_col2:
        st.metric('Remaining Weight Total', f"{totals['remainingWeight']:.3f}g", delta=f"target {original_remaining:.3f}g")
    with total_col3:
        st.metric('Cost Total', f"${totals['cost']:.2f}", delta=f"target ${original_cost:.2f}")

    errors = validate_split_preview_rows(filament, edited_rows)
    for error in errors:
        st.error(f'❌ {error}')

    if not _is_admin_user():
        st.info('An admin account is required to create the backup and apply this split.')

    apply_col, cancel_col = st.columns(2)
    with apply_col:
        if st.button(
            '✅ Confirm split',
            key=f'confirm_split_preview_{filament_id}',
            disabled=bool(errors) or not _is_admin_user(),
        ):
            success, error, data = _api_mutation(
                'POST',
                f'/api/filaments/{filament_id}/split-colors',
                payload={'items': edited_rows},
            )
            if success:
                backup_path = str(data.get('backup', {}).get('path', '') or '')
                if backup_path:
                    st.session_state['last_split_backup_path'] = backup_path
                clear_split_preview_state(filament_id)
                rerun_preserving_inventory_view(
                    group_id=group_id,
                    bundle_group_id=bundle_group_id,
                    item_id=filament_id,
                    message='Splitting bundled colors...',
                    clear_cache=True,
                )
            else:
                st.error(f'❌ {error}')
    with cancel_col:
        if st.button('❌ Cancel split', key=f'cancel_split_preview_{filament_id}'):
            clear_split_preview_state(filament_id)
            rerun_preserving_inventory_view(
                group_id=group_id,
                bundle_group_id=bundle_group_id,
                item_id=filament_id,
            )


def render_value_chips(label: str, values: Iterable[Any]) -> None:
    """Render one or more wrapped badge values for colors/brands inside a bundle row."""
    items = unique_normalized_values(values)
    if not items:
        return

    normalized_label = label.casefold()
    if normalized_label.startswith('color'):
        chip_renderer = render_color_chip
    elif normalized_label.startswith('brand'):
        chip_renderer = render_brand_chip
    else:
        chip_renderer = render_neutral_chip
    chips = ''.join(
        chip_renderer(item)
        for item in items
    )
    st.markdown(
        (
            '<div class="value-chip-block">'
            f'<div class="value-chip-label">{html.escape(label)}</div>'
            f'<div class="value-chip-list">{chips}</div>'
            '</div>'
        ),
        unsafe_allow_html=True,
    )


def filament_brands(filament: Dict[str, Any]) -> List[str]:
    """Return the underlying brand list for a bundle-style filament record."""
    return parse_brand_values(filament.get('brand'), filament.get('brands'))


def filament_brand_label(filament: Dict[str, Any]) -> str:
    """Return the human-readable brand summary for a bundle card."""
    return build_brand_summary(filament_brands(filament))


def filament_colors(filament: Dict[str, Any]) -> List[str]:
    """Return the underlying color list for a bundle-style filament record."""
    return parse_color_values(filament.get('color'), filament.get('colors'))


def filament_color_label(filament: Dict[str, Any]) -> str:
    """Return the human-readable color summary for a bundle card."""
    return build_color_summary(filament_colors(filament))


def brand_filter_options(filaments: List[Dict[str, Any]]) -> List[str]:
    """Flatten bundle brand lists into sidebar filter options."""
    unique_brands = set()
    for filament in filaments:
        unique_brands.update(filament_brands(filament))
    return sorted(unique_brands, key=lambda brand: brand.casefold())


def filament_type_filter_options(filaments: List[Dict[str, Any]]) -> Dict[str, Dict[str, str]]:
    """Build one dropdown map with material-level and material-color options."""
    options: Dict[str, Dict[str, str]] = {
        "All": {"material": "All", "color": "All"}
    }

    materials = sorted(
        {
            str(f.get('material', '') or '').strip()
            for f in filaments
            if str(f.get('material', '') or '').strip()
        },
        key=str.casefold,
    )
    for material in materials:
        material_name = str(material)
        options[f"{material_name} (all colors)"] = {
            "material": material_name,
            "color": "All",
        }

        material_colors = sorted(
            {
                color
                for filament in filaments
                if filament.get('material') == material_name
                for color in filament_colors(filament)
            },
            key=lambda color: color.casefold(),
        )
        for color in material_colors:
            options[f"{material_name} -- {color}"] = {
                "material": material_name,
                "color": color,
            }

    return options


def normalize_group_value(value: Any) -> str:
    """Normalize display values for case-insensitive spool grouping."""
    return ' '.join(str(value or '').split()).casefold()


def normalize_diameter(value: Any) -> str:
    """Normalize diameter values so 1.75 and 1.75mm group together."""
    raw_value = str(value or '').strip().casefold().replace('mm', '').strip()
    if not raw_value:
        return ''

    try:
        return f"{float(raw_value):.3f}".rstrip('0').rstrip('.')
    except (TypeError, ValueError):
        return normalize_group_value(raw_value)


def filament_material_label(filament: Dict[str, Any]) -> str:
    """Return a readable material label with a safe fallback."""
    return str(filament.get('material', '') or '').strip() or 'Unknown material'


def build_material_group_key(filament: Dict[str, Any]) -> str:
    """Build a normalized top-level material grouping key."""
    return normalize_group_value(filament_material_label(filament))


def inventory_material_group_id(material: Any) -> str:
    """Build the expander state id for one material group."""
    normalized_material = normalize_group_value(material)
    return inventory_group_id(normalized_material or 'unknown-material')


def inventory_material_group_id_for_filament(filament: Dict[str, Any]) -> str:
    """Build the material-group expander id for one filament row."""
    return inventory_material_group_id(filament_material_label(filament))


def spool_group_color_label(filament: Dict[str, Any]) -> str:
    """Return a readable color label for spool-group headers."""
    return filament_color_label(filament).strip() or 'Unknown color'


def spool_group_brand_label(filament: Dict[str, Any]) -> str:
    """Return a readable brand label for spool-group headers."""
    return filament_brand_label(filament).strip() or 'Unknown brand'


def format_diameter_label(value: Any) -> str:
    """Return a readable diameter label or blank when unavailable."""
    normalized = normalize_diameter(value)
    return f'{normalized}mm' if normalized else ''


def build_spool_group_key(filament: Dict[str, Any]) -> tuple[str, str, str, str]:
    """Build a normalized grouping key for identical spool types."""
    return (
        normalize_group_value(filament_material_label(filament)),
        normalize_group_value(spool_group_color_label(filament)),
        normalize_group_value(spool_group_brand_label(filament)),
        normalize_diameter(filament.get('diameter')),
    )


def inventory_group_id_for_filament(filament: Dict[str, Any]) -> str:
    """Build the expander state id for one spool-display group."""
    return inventory_group_id('__'.join(build_spool_group_key(filament)))


def _normalized_state_id_list(raw_value: Any) -> List[str]:
    """Normalize a session-stored list of ids into a deduplicated ordered list."""
    if isinstance(raw_value, str):
        candidates = [raw_value]
    elif isinstance(raw_value, (list, tuple, set)):
        candidates = list(raw_value)
    else:
        candidates = []

    seen: set[str] = set()
    normalized_ids: List[str] = []
    for value in candidates:
        normalized_value = str(value or '').strip()
        if normalized_value and normalized_value not in seen:
            seen.add(normalized_value)
            normalized_ids.append(normalized_value)
    return normalized_ids


def expanded_bundle_group_ids() -> List[str]:
    """Return the remembered open bundle-group ids for nested bundle boxes."""
    return _normalized_state_id_list(st.session_state.get(EXPANDED_BUNDLE_GROUPS_STATE_KEY, []))


def set_expanded_bundle_groups(bundle_group_ids: Iterable[str]) -> None:
    """Persist the ordered set of open bundle-group ids in session state."""
    normalized_ids = _normalized_state_id_list(list(bundle_group_ids))
    if normalized_ids:
        st.session_state[EXPANDED_BUNDLE_GROUPS_STATE_KEY] = normalized_ids
    else:
        st.session_state.pop(EXPANDED_BUNDLE_GROUPS_STATE_KEY, None)


def set_bundle_group_expanded(bundle_group_id: str, expanded: bool) -> None:
    """Open or close one nested bundle-group box while keeping ids stable."""
    current_group_ids = expanded_bundle_group_ids()
    if expanded:
        if bundle_group_id and bundle_group_id not in current_group_ids:
            current_group_ids.append(bundle_group_id)
    else:
        current_group_ids = [group_id for group_id in current_group_ids if group_id != bundle_group_id]
        if str(st.session_state.get(ACTIVE_BUNDLE_GROUP_STATE_KEY, '') or '') == bundle_group_id:
            st.session_state.pop(ACTIVE_BUNDLE_GROUP_STATE_KEY, None)

    set_expanded_bundle_groups(current_group_ids)


def summarize_material_group(filaments: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Return display metadata for one top-level material group."""
    first_filament = filaments[0]
    total_weight = sum(float(filament.get('weight', 0) or 0) for filament in filaments)
    total_remaining = sum(float(filament.get('remainingWeight', 0) or 0) for filament in filaments)
    spool_count = len(filaments)
    unique_colors = group_unique_colors(filaments)
    remaining_pct = (total_remaining / total_weight * 100) if total_weight > 0 else 0.0

    return {
        'groupId': inventory_material_group_id_for_filament(first_filament),
        'material': filament_material_label(first_filament),
        'colorCount': len(unique_colors),
        'spoolCount': spool_count,
        'uniqueColors': unique_colors,
        'totalWeight': total_weight,
        'totalRemaining': total_remaining,
        'remainingPct': remaining_pct,
        'filaments': filaments,
    }


def format_material_group_title(summary: Dict[str, Any]) -> str:
    """Return the top-level expander title for one material group."""
    material = str(summary.get('material', '') or 'Unknown material')
    color_count = int(summary.get('colorCount', 0) or 0)
    spool_count = int(summary.get('spoolCount', 0) or 0)
    total_remaining = float(summary.get('totalRemaining', 0) or 0)
    return (
        f"🧵 {material} · "
        f"{color_count} color{'' if color_count == 1 else 's'} · "
        f"{spool_count} spool{'' if spool_count == 1 else 's'} · "
        f"{total_remaining:.0f}g remaining"
    )


def group_by_material(filaments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group filaments into top-level material summaries for dashboard rendering."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    group_order: Dict[str, str] = {}
    for filament in filaments:
        material_key = build_material_group_key(filament)
        groups.setdefault(material_key, []).append(filament)
        group_order.setdefault(material_key, filament_material_label(filament))

    sorted_keys = sorted(group_order, key=lambda key: group_order[key].casefold())
    return [summarize_material_group(groups[group_key]) for group_key in sorted_keys]


def summarize_spool_group(filaments: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Return display metadata for one identical-spool dashboard group."""
    first_filament = filaments[0]
    total_weight = sum(float(filament.get('weight', 0) or 0) for filament in filaments)
    total_remaining = sum(float(filament.get('remainingWeight', 0) or 0) for filament in filaments)
    spool_count = len(filaments)
    remaining_pct = (total_remaining / total_weight * 100) if total_weight > 0 else 0.0

    return {
        'groupId': inventory_group_id_for_filament(first_filament),
        'material': filament_material_label(first_filament),
        'color': spool_group_color_label(first_filament),
        'brand': spool_group_brand_label(first_filament),
        'diameterLabel': format_diameter_label(first_filament.get('diameter')),
        'spoolCount': spool_count,
        'totalWeight': total_weight,
        'totalRemaining': total_remaining,
        'remainingPct': remaining_pct,
        'filaments': filaments,
    }


def format_spool_group_title(summary: Dict[str, Any]) -> str:
    """Return the subgroup title for one identical filament type."""
    spool_count = int(summary.get('spoolCount', 0) or 0)
    title_parts = [
        str(summary.get('color', '') or 'Unknown color'),
        str(summary.get('brand', '') or 'Unknown brand'),
    ]
    diameter_label = str(summary.get('diameterLabel', '') or '').strip()
    if diameter_label:
        title_parts.append(diameter_label)
    title_parts.append(f"{spool_count} spool{'' if spool_count == 1 else 's'}")
    title_parts.append(f"{float(summary.get('totalRemaining', 0) or 0):.0f}g remaining")
    return f"🧵 {' · '.join(title_parts)}"


def group_filaments_by_spool_type(filaments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group identical filament types for display while preserving spool records."""
    groups: Dict[tuple[str, str, str, str], List[Dict[str, Any]]] = {}
    for filament in filaments:
        group_key = build_spool_group_key(filament)
        if group_key not in groups:
            groups[group_key] = []
        groups[group_key].append(filament)

    sorted_keys = sorted(groups, key=lambda key: (key[1], key[2], key[3]))
    return [summarize_spool_group(groups[group_key]) for group_key in sorted_keys]


def filter_filaments(
    all_filaments: List[Dict[str, Any]],
    view_mode: str,
    selected_material: str,
    selected_color: str,
    selected_brand: str,
    search_query: str,
    low_stock_only: bool = False
) -> List[Dict[str, Any]]:
    """Filter filaments based on criteria."""
    if isinstance(search_query, bool):
        # Backward compatibility for older call sites/tests that predate
        # the selected_color parameter.
        low_stock_only = search_query
        search_query = selected_brand
        selected_brand = selected_color
        selected_color = "All"

    filtered = []
    search_lower = (search_query or '').lower()

    for filament in all_filaments:
        is_archived = filament.get('archived', False)

        if view_mode in ("Active Spools", "Active Bundles") and is_archived:
            continue
        if view_mode in ("Archived Spools", "Archived Bundles") and not is_archived:
            continue

        if selected_material != "All" and filament.get('material') != selected_material:
            continue

        if selected_color != "All" and selected_color not in filament_colors(filament):
            continue

        if selected_brand != "All" and filament.get('brand') != selected_brand:
            if selected_brand not in filament_brands(filament):
                continue

        if search_lower:
            haystack = " ".join([
                filament_brand_label(filament),
                str(filament.get('material', '')),
                filament_color_label(filament),
                str(filament.get('notes', ''))
            ]).lower()
            if search_lower not in haystack:
                continue

        if low_stock_only and remaining_ratio(filament) >= 0.2:
            continue

        filtered.append(filament)

    return filtered


def sort_filaments(filaments: List[Dict[str, Any]], sort_key: str) -> List[Dict[str, Any]]:
    """Sort filaments based on the specified key."""
    if not filaments:
        return filaments

    if sort_key == "lastUsed":
        # Sort by most recent activity (either lastUsed or updatedAt)
        # This treats manual weight adjustments as "recent activity"
        def get_most_recent_activity(fil: Dict[str, Any]) -> str:
            last_used = fil.get('lastUsed') or ''
            updated_at = fil.get('updatedAt') or ''
            # Return the most recent timestamp between lastUsed and updatedAt
            return max(last_used, updated_at) if last_used and updated_at else (last_used or updated_at)
        
        return sorted(filaments, key=get_most_recent_activity, reverse=True)
    if sort_key == "usage":
        return sorted(filaments, key=lambda x: used_weight(x), reverse=True)
    if sort_key == "usage_asc":
        return sorted(filaments, key=lambda x: used_weight(x))
    if sort_key == "stock_low":
        return sorted(filaments, key=lambda x: remaining_ratio(x))
    if sort_key == "stock_high":
        return sorted(filaments, key=lambda x: remaining_ratio(x), reverse=True)
    if sort_key == "purchase_new":
        return sorted(filaments, key=lambda x: x.get('purchaseDate') or '1970-01-01', reverse=True)
    if sort_key == "purchase_old":
        return sorted(filaments, key=lambda x: x.get('purchaseDate') or '1970-01-01')
    if sort_key == "brand":
        return sorted(filaments, key=lambda x: x.get('brand') or '')
    if sort_key == "brand_desc":
        return sorted(filaments, key=lambda x: x.get('brand') or '', reverse=True)
    if sort_key == "material":
        return sorted(filaments, key=lambda x: x.get('material') or '')
    if sort_key == "color":
        return sorted(filaments, key=lambda x: x.get('color') or '')
    if sort_key == "cost_desc":
        return sorted(filaments, key=lambda x: x.get('cost') or 0, reverse=True)
    if sort_key == "cost":
        return sorted(filaments, key=lambda x: x.get('cost') or 0)

    return filaments


def show_loader(message: str = "Loading..."):
    """Render animated loader and return placeholder so caller can clear it."""
    placeholder = st.empty()
    placeholder.markdown(
        f"""
        <div class="loader-screen">
            <div class="loader"></div>
            <div>{message}</div>
        </div>
        """,
        unsafe_allow_html=True
    )
    return placeholder


def queue_loader_message(message: str) -> None:
    """Set loader message for the next rerun."""
    st.session_state[LOADER_MESSAGE_KEY] = message


def rerun_with_loader(message: str, clear_cache: bool = False) -> None:
    """Queue a loader message, optionally clear cached API reads, and rerun."""
    queue_loader_message(message)
    if clear_cache:
        load_filaments.clear()
    st.rerun()


def sanitize_anchor_fragment(value: Any) -> str:
    """Return a safe fragment for HTML anchors and session-tracked focus ids."""
    text = re.sub(r'[^a-zA-Z0-9_-]+', '-', str(value or '').strip())
    text = text.strip('-')
    return text or 'inventory-item'


def inventory_group_id(material: Any) -> str:
    """Build a stable material-group id for expander state."""
    return f"group-{sanitize_anchor_fragment(material)}"


def inventory_group_anchor_id(group_id: str) -> str:
    """Build the scroll anchor id for one material group."""
    return f"anchor-{sanitize_anchor_fragment(group_id)}"


def inventory_item_anchor_id(item_id: Any) -> str:
    """Build the scroll anchor id for one filament row."""
    return f"item-{sanitize_anchor_fragment(item_id)}"


def render_inventory_anchor(anchor_id: str) -> None:
    """Render a safe anchor target used for scroll restoration after reruns."""
    st.markdown(f'<div id="{html.escape(anchor_id)}"></div>', unsafe_allow_html=True)


def preserve_inventory_context(
    group_id: str | None = None,
    bundle_group_id: str | None = None,
    item_id: str | None = None,
    action_item_id: str | None = None,
) -> None:
    """Remember which inventory group/item should stay visible after reruns."""
    if group_id:
        st.session_state[EXPANDED_GROUP_STATE_KEY] = group_id
        st.session_state[SCROLL_ANCHOR_STATE_KEY] = inventory_group_anchor_id(group_id)

    if bundle_group_id:
        st.session_state[ACTIVE_BUNDLE_GROUP_STATE_KEY] = bundle_group_id
        set_bundle_group_expanded(bundle_group_id, True)

    if item_id:
        item_text = str(item_id)
        st.session_state[EXPANDED_ITEM_STATE_KEY] = item_text
        st.session_state[ACTIVE_SPOOL_ID_STATE_KEY] = item_text
        st.session_state[SCROLL_ANCHOR_STATE_KEY] = inventory_item_anchor_id(item_text)

    if action_item_id or item_id:
        active_item_id = str(action_item_id or item_id or '')
        st.session_state[ACTIVE_ACTION_ITEM_STATE_KEY] = active_item_id
        st.session_state[ACTIVE_SPOOL_ID_STATE_KEY] = active_item_id


def rerun_preserving_inventory_view(
    group_id: str | None = None,
    bundle_group_id: str | None = None,
    item_id: str | None = None,
    action_item_id: str | None = None,
    message: str | None = None,
    clear_cache: bool = False,
) -> None:
    """Preserve the active inventory area, then rerun with or without a loader."""
    preserve_inventory_context(
        group_id=group_id,
        bundle_group_id=bundle_group_id,
        item_id=item_id,
        action_item_id=action_item_id,
    )
    if message:
        rerun_with_loader(message, clear_cache=clear_cache)
    else:
        st.rerun()


def filament_has_active_inventory_state(filament_id: str) -> bool:
    """Return whether a filament row is currently showing inline edit or confirm UI."""
    state_keys = [
        f'editing_{filament_id}',
        f'confirm_save_{filament_id}',
        f'confirm_delete_{filament_id}',
        f'confirm_archive_{filament_id}',
        f'confirm_finish_{filament_id}',
        f'confirm_restore_{filament_id}',
        f'split_preview_open_{filament_id}',
    ]
    return any(bool(st.session_state.get(key)) for key in state_keys)


def should_expand_inventory_group(group_id: str, group_filaments: List[Dict[str, Any]]) -> bool:
    """Keep a material expander open while it owns the current active inventory UI."""
    if str(st.session_state.get(EXPANDED_GROUP_STATE_KEY, '') or '') == group_id:
        return True

    open_bundle_groups = set(expanded_bundle_group_ids())
    if any(
        inventory_group_id_for_filament(filament) in open_bundle_groups
        for filament in group_filaments
    ):
        return True

    remembered_item_ids = {
        str(st.session_state.get(EXPANDED_ITEM_STATE_KEY, '') or ''),
        str(st.session_state.get(ACTIVE_ACTION_ITEM_STATE_KEY, '') or ''),
        str(st.session_state.get(ACTIVE_SPOOL_ID_STATE_KEY, '') or ''),
        str(st.session_state.get(PENDING_DELETE_SPOOL_ID_STATE_KEY, '') or ''),
        str(st.session_state.get(EDITING_SPOOL_ID_STATE_KEY, '') or ''),
    }
    if any(
        str(filament.get('id', '') or '') in remembered_item_ids
        for filament in group_filaments
    ):
        return True

    return any(
        filament_has_active_inventory_state(str(filament.get('id', '') or ''))
        for filament in group_filaments
    )


def should_expand_bundle_group(bundle_group_id: str, group_filaments: List[Dict[str, Any]]) -> bool:
    """Keep a nested bundle box open while it owns active spool UI or remembered state."""
    if bundle_group_id in set(expanded_bundle_group_ids()):
        return True

    if str(st.session_state.get(ACTIVE_BUNDLE_GROUP_STATE_KEY, '') or '') == bundle_group_id:
        return True

    group_filament_ids = {
        str(filament.get('id', '') or '')
        for filament in group_filaments
    }
    remembered_item_ids = {
        str(st.session_state.get(EXPANDED_ITEM_STATE_KEY, '') or ''),
        str(st.session_state.get(ACTIVE_ACTION_ITEM_STATE_KEY, '') or ''),
        str(st.session_state.get(ACTIVE_SPOOL_ID_STATE_KEY, '') or ''),
        str(st.session_state.get(PENDING_DELETE_SPOOL_ID_STATE_KEY, '') or ''),
        str(st.session_state.get(EDITING_SPOOL_ID_STATE_KEY, '') or ''),
    }
    if group_filament_ids.intersection({item_id for item_id in remembered_item_ids if item_id}):
        return True

    return any(
        filament_has_active_inventory_state(filament_id)
        for filament_id in group_filament_ids
    )


def render_pending_inventory_scroll_restore() -> None:
    """Scroll the browser back to the active inventory anchor after reruns."""
    anchor_id = str(st.session_state.pop(SCROLL_ANCHOR_STATE_KEY, '') or '')
    if not anchor_id:
        return

    group_id = str(st.session_state.get(EXPANDED_GROUP_STATE_KEY, '') or '')
    fallback_anchor_id = inventory_group_anchor_id(group_id) if group_id else ''
    components.html(
        (
            '<script>'
            f'const anchorId = {json.dumps(anchor_id)};'
            f'const fallbackAnchorId = {json.dumps(fallback_anchor_id)};'
            'const resolveDoc = () => (window.parent && window.parent.document) ? window.parent.document : document;'
            'const scrollToAnchor = () => {'
            '  const rootDoc = resolveDoc();'
            '  const target = (anchorId && rootDoc.getElementById(anchorId)) || '
            '    (fallbackAnchorId && rootDoc.getElementById(fallbackAnchorId));'
            '  if (target) {'
            '    target.scrollIntoView({block: "center", behavior: "auto"});'
            '  }'
            '};'
            'setTimeout(scrollToAnchor, 0);'
            'setTimeout(scrollToAnchor, 120);'
            'setTimeout(scrollToAnchor, 350);'
            '</script>'
        ),
        height=0,
    )


# Main app
def main():
    st.title("🎯 3D Filament Inventory Dashboard")
    _bootstrap_auth_state()
    _render_auth_sidebar()

    if not _is_logged_in():
        _render_login_gate(API_BASE_URL)
        return
    
    # Load data
    loader_message = st.session_state.pop(LOADER_MESSAGE_KEY, DEFAULT_LOADER_MESSAGE)
    loading_placeholder = show_loader(loader_message)
    if loader_message != DEFAULT_LOADER_MESSAGE:
        time.sleep(0.35)
    all_filaments, load_error = load_filaments(API_BASE_URL)
    loading_placeholder.empty()

    if load_error:
        st.error('❌ Unable to load inventory from the host API.')
        st.code(API_BASE_URL)
        st.info(
            'If you are on the host PC, run start_host_services.bat. If you are on a LAN laptop, reconnect to the '
            'host dashboard URL after the services restart.'
        )
        st.caption(load_error)
        st.stop()

    st.sidebar.divider()

    # Sidebar filters
    st.sidebar.header("🔍 Filters & Sorting")
    
    # Archive filter (NEW)
    view_mode = st.sidebar.radio(
        "📦 View Mode",
        options=["Active Bundles", "Archived Bundles", "All Bundles"],
        index=0
    )
    
    active_filaments = [f for f in all_filaments if not f.get('archived', False)]
    archived_filaments = [f for f in all_filaments if f.get('archived', False)]
    stats = calculate_stats(active_filaments)
    
    # Filament type filter (material + optional color)
    filament_type_options = filament_type_filter_options(all_filaments)
    selected_type = st.sidebar.selectbox(
        "Filter by Filament Type",
        list(filament_type_options.keys()),
    )
    selected_material = filament_type_options[selected_type]["material"]
    selected_color = filament_type_options[selected_type]["color"]
    
    # Brand filter
    brands = brand_filter_options(all_filaments)
    selected_brand = st.sidebar.selectbox("Filter by Brand", ["All"] + brands)
    
    # Search
    search_query = st.sidebar.text_input("🔎 Search", "")
    
    # Sort options
    sort_options = {
        "Recently Used": "lastUsed",
        "Most Used": "usage",
        "Least Used": "usage_asc",
        "Low Stock First": "stock_low",
        "High Stock First": "stock_high",
        "Newest Purchase": "purchase_new",
        "Oldest Purchase": "purchase_old",
        "Brand (A-Z)": "brand",
        "Brand (Z-A)": "brand_desc",
        "Material": "material",
        "Color (A-Z)": "color",
        "Cost (High-Low)": "cost_desc",
        "Cost (Low-High)": "cost"
    }
    
    selected_sort = st.sidebar.selectbox("📊 Sort by", list(sort_options.keys()))
    
    # Show low stock only toggle
    show_low_stock_only = st.sidebar.checkbox("⚠️ Show Low Stock Only", False)
    
    # Auto-Archive button
    st.sidebar.divider()
    if st.session_state.get('confirm_auto_archive'):
        st.sidebar.warning("⚠️ Create approval requests for all empty bundles?")
        if st.sidebar.button("✅ Yes, request auto-archive", key="confirm_auto_archive_yes"):
            st.session_state.pop('confirm_auto_archive', None)

            empty_bundles = [
                f for f in all_filaments
                if (f.get('remainingWeight') or 0) <= 0 and not f.get('archived', False)
            ]
            if not empty_bundles:
                st.sidebar.info("No empty bundles to archive")
            else:
                success_count = 0
                errors: List[str] = []
                for bundle in empty_bundles:
                    success, error, _ = _propose_change('archive_item', str(bundle.get('id', '')))
                    if success:
                        success_count += 1
                    else:
                        errors.append(error)

                if success_count:
                    st.sidebar.success(f"Created {success_count} archive request(s)")
                    rerun_with_loader("Refreshing dashboard...", clear_cache=True)
                if errors:
                    st.sidebar.error(f"❌ {errors[0]}")
        if st.sidebar.button("❌ Cancel", key="confirm_auto_archive_no"):
            st.session_state.pop('confirm_auto_archive', None)
            st.rerun()
    else:
        if _is_logged_in():
            if st.sidebar.button("🗄️ Request Auto-Archive"):
                st.session_state['confirm_auto_archive'] = True
                st.rerun()
            st.sidebar.caption('Creates approval requests for every empty active bundle.')
        else:
            st.sidebar.caption("Login to request auto-archive")

    # Admin tools are shown high on the page so account management is easy to find.
    _render_admin_review_panel()
    _render_admin_user_panel()
    _render_user_mode_banner()
    
    # Statistics cards
    st.header("📊 Inventory Overview")
    col1, col2, col3, col4, col5 = st.columns(5)
    
    with col1:
        st.metric("Active Bundles", stats['total_spools'])
    with col2:
        st.metric("Archived Bundles", len(archived_filaments))
    with col3:
        st.metric("Total Weight", f"{stats['total_weight']:.0f}g")
    with col4:
        st.metric("Remaining", f"{stats['remaining_weight']:.0f}g")
    with col5:
        st.metric("⚠️ Low Stock", stats['low_stock_count'])
    
    sort_key = sort_options[selected_sort]
    filtered_filaments = sort_filaments(
        filter_filaments(
            all_filaments,
            view_mode,
            selected_material,
            selected_color,
            selected_brand,
            search_query,
            show_low_stock_only
        ),
        sort_key
    )
    
    # Charts
    if filtered_filaments:
        st.header("📈 Visualizations")
        
        chart_col1, chart_col2 = st.columns(2)
        
        with chart_col1:
            # Material distribution pie chart
            df = pd.DataFrame(filtered_filaments)
            material_counts = df.groupby('material', dropna=False)['remainingWeight'].sum()
            material_counts = material_counts[material_counts > 0]
            if material_counts.empty:
                material_counts = df.groupby('material', dropna=False)['weight'].sum()
            fig = px.pie(
                values=material_counts.values, 
                names=material_counts.index,
                title="Material Distribution (by remaining weight)"
            )
            st.plotly_chart(fig, use_container_width=True)
        
        with chart_col2:
            # Stock levels bar chart
            df['stock_pct'] = df.apply(remaining_ratio, axis=1) * 100
            df['label'] = [
                f"{str(filament.get('material', ''))} ({filament_color_label(filament)})".strip()
                for filament in filtered_filaments
            ]

            fig = px.bar(
                df.head(10),
                x='label',
                y='stock_pct',
                title="Stock Levels (Top 10)",
                labels={'label': 'Filament', 'stock_pct': 'Stock %'},
                color='stock_pct',
                color_continuous_scale=['red', 'yellow', 'green']
            )
            st.plotly_chart(fig, use_container_width=True)
    
    # Filament list — top-level by material, then subgrouped by identical spool type
    st.header(f"🎨 Filament Bundles ({len(filtered_filaments)})")

    if not filtered_filaments:
        st.info("No filament bundles found. Add stock to create your first bundle.")
    else:
        material_groups = group_by_material(filtered_filaments)
        material_subgroup_summaries: Dict[str, List[Dict[str, Any]]] = {}
        visible_group_ids = {str(group.get('groupId', '') or '') for group in material_groups}
        visible_item_ids = {str(f.get('id', '') or '') for f in filtered_filaments}
        visible_bundle_group_ids: set[str] = set()

        for material_summary in material_groups:
            material_group_id = str(material_summary.get('groupId', '') or '')
            subgroup_summaries = group_filaments_by_spool_type(list(material_summary.get('filaments', [])))
            material_subgroup_summaries[material_group_id] = subgroup_summaries
            visible_bundle_group_ids.update(
                str(subgroup.get('groupId', '') or '')
                for subgroup in subgroup_summaries
                if str(subgroup.get('groupId', '') or '')
            )

        stored_group_id = str(st.session_state.get(EXPANDED_GROUP_STATE_KEY, '') or '')
        if stored_group_id and stored_group_id not in visible_group_ids:
            st.session_state.pop(EXPANDED_GROUP_STATE_KEY, None)

        stored_bundle_group_ids = expanded_bundle_group_ids()
        pruned_bundle_group_ids = [
            bundle_group_id
            for bundle_group_id in stored_bundle_group_ids
            if bundle_group_id in visible_bundle_group_ids
        ]
        if pruned_bundle_group_ids != stored_bundle_group_ids:
            set_expanded_bundle_groups(pruned_bundle_group_ids)

        active_bundle_group_id = str(st.session_state.get(ACTIVE_BUNDLE_GROUP_STATE_KEY, '') or '')
        if active_bundle_group_id and active_bundle_group_id not in visible_bundle_group_ids:
            st.session_state.pop(ACTIVE_BUNDLE_GROUP_STATE_KEY, None)

        stored_item_id = str(st.session_state.get(EXPANDED_ITEM_STATE_KEY, '') or '')
        if stored_item_id and stored_item_id not in visible_item_ids:
            st.session_state.pop(EXPANDED_ITEM_STATE_KEY, None)
            st.session_state.pop(ACTIVE_ACTION_ITEM_STATE_KEY, None)

        for state_key in (
            ACTIVE_SPOOL_ID_STATE_KEY,
            PENDING_DELETE_SPOOL_ID_STATE_KEY,
            EDITING_SPOOL_ID_STATE_KEY,
        ):
            stored_spool_id = str(st.session_state.get(state_key, '') or '')
            if stored_spool_id and stored_spool_id not in visible_item_ids:
                st.session_state.pop(state_key, None)

        for material_summary in material_groups:
            material_filaments = list(material_summary.get('filaments', []))
            if not material_filaments:
                continue

            group_id = str(material_summary.get('groupId', '') or '')
            expander_label = format_material_group_title(material_summary)
            render_inventory_anchor(inventory_group_anchor_id(group_id))
            with st.expander(expander_label, expanded=should_expand_inventory_group(group_id, material_filaments)):
                spool_count = int(material_summary.get('spoolCount', 0) or 0)
                group_total_weight = float(material_summary.get('totalWeight', 0) or 0)
                group_total_remaining = float(material_summary.get('totalRemaining', 0) or 0)
                group_remaining_pct = float(material_summary.get('remainingPct', 0) or 0)
                st.caption(
                    f"{spool_count} spool{'' if spool_count == 1 else 's'}  ·  "
                    f"{group_total_remaining:.0f}g / {group_total_weight:.0f}g total  "
                    f"({group_remaining_pct:.1f}%)"
                )

                subgroup_summaries = material_subgroup_summaries.get(group_id, [])
                for subgroup_summary in subgroup_summaries:
                    subgroup_filaments = list(subgroup_summary.get('filaments', []))
                    if not subgroup_filaments:
                        continue

                    bundle_group_id = str(subgroup_summary.get('groupId', '') or '')
                    subgroup_title = format_spool_group_title(subgroup_summary)
                    subgroup_spool_count = int(subgroup_summary.get('spoolCount', 0) or 0)
                    display_subgroup_title = subgroup_title[2:] if subgroup_title.startswith('🧵 ') else subgroup_title
                    bundle_expanded = should_expand_bundle_group(bundle_group_id, subgroup_filaments)
                    with st.container(border=True):
                        if st.button(
                            f"{'▼' if bundle_expanded else '▶'} {display_subgroup_title}",
                            key=f'toggle_bundle_{bundle_group_id}',
                            help='Show or hide spool details for this bundle.',
                            use_container_width=True,
                        ):
                            set_bundle_group_expanded(bundle_group_id, not bundle_expanded)
                            rerun_preserving_inventory_view(
                                group_id=group_id,
                                bundle_group_id=bundle_group_id if not bundle_expanded else None,
                            )

                        if not bundle_expanded:
                            continue

                        for spool_index, filament in enumerate(subgroup_filaments, start=1):
                            remaining_pct = remaining_ratio(filament) * 100
                            is_low_stock = remaining_pct < 20
                            colors = filament_colors(filament)
                            brand_label = filament_brand_label(filament)
                            color_label = filament_color_label(filament)
                            brands = filament_brands(filament)
                            color_heading = colors[0] if len(colors) == 1 else value_count_label(colors, 'color')
                            spool_label = f"Spool {spool_index}" if subgroup_spool_count > 1 else color_heading
                            notes_text = str(filament.get('notes', '') or '').strip()

                            is_archived = filament.get('archived', False)
                            editing_key = f'editing_{filament["id"]}'
                            is_editing = st.session_state.get(editing_key, False)
                            _fid = filament['id']
                            _label = f"**{color_label} {filament['material']}**"
                            render_inventory_anchor(inventory_item_anchor_id(_fid))

                            if is_editing:
                                _confirm_save_key = f'confirm_save_{filament["id"]}'
                                _pending_save_key = f'pending_save_{filament["id"]}'
                                edit_title = f"{color_label} {filament['material']}"
                                if subgroup_spool_count > 1:
                                    edit_title = f"{edit_title} · Spool {spool_index}"
                                st.markdown(f"✏️ **Editing: {edit_title}**")
                                with st.form(key=f"edit_form_{filament['id']}"):
                                    edit_brand = st.text_input(
                                        "Brand",
                                        value=brand_label,
                                        help="Use commas to keep multiple brands on the same bundle.",
                                    )
                                    edit_color = st.text_input(
                                        "Color",
                                        value=color_label,
                                        help="Use commas to keep multiple colors on the same bundle.",
                                    )
                                    edit_material = st.selectbox(
                                        "Material",
                                        ["PLA", "ABS", "PETG", "TPU", "ASA", "Other"],
                                        index=["PLA", "ABS", "PETG", "TPU", "ASA", "Other"].index(filament['material'])
                                        if filament['material'] in ["PLA", "ABS", "PETG", "TPU", "ASA", "Other"] else 0
                                    )
                                    edit_weight = st.number_input("Original Weight (g)", value=float(filament['weight']), min_value=0.0)
                                    edit_remaining = st.number_input("Remaining Weight (g)", value=float(filament['remainingWeight']), min_value=0.0)
                                    edit_diameter = st.selectbox(
                                        "Diameter (mm)",
                                        [1.75, 2.85, 3.0],
                                        index=[1.75, 2.85, 3.0].index(filament['diameter'])
                                        if filament['diameter'] in [1.75, 2.85, 3.0] else 0
                                    )
                                    edit_cost = st.number_input("Cost ($)", value=float(filament.get('cost', 0)), min_value=0.0, step=0.01)
                                    edit_notes = st.text_area("Notes", value=filament.get('notes', ''))

                                    save_col, cancel_col = st.columns(2)
                                    with save_col:
                                        save_clicked = st.form_submit_button("💾 Save")
                                    with cancel_col:
                                        cancel_clicked = st.form_submit_button("❌ Cancel")

                                    if save_clicked:
                                        st.session_state[_pending_save_key] = {
                                            'brand': edit_brand,
                                            'color': edit_color,
                                            'material': edit_material,
                                            'weight': float(edit_weight),
                                            'remainingWeight': float(edit_remaining),
                                            'diameter': float(edit_diameter),
                                            'cost': float(edit_cost),
                                            'notes': edit_notes,
                                        }
                                        st.session_state[_confirm_save_key] = True

                                    if cancel_clicked:
                                        st.session_state.pop(_confirm_save_key, None)
                                        st.session_state.pop(_pending_save_key, None)
                                        st.session_state[editing_key] = False
                                        st.session_state.pop(EDITING_SPOOL_ID_STATE_KEY, None)
                                        rerun_preserving_inventory_view(
                                            group_id=group_id,
                                            bundle_group_id=bundle_group_id,
                                            item_id=str(_fid),
                                        )

                                if st.session_state.get(_confirm_save_key):
                                    _pending = st.session_state.get(_pending_save_key, {})
                                    st.warning(
                                        f"⚠️ Save changes to "
                                        f"**{_pending.get('brand', '')} {_pending.get('color', '')}**?"
                                    )
                                    _save_yes_col, _save_no_col = st.columns(2)
                                    with _save_yes_col:
                                        if st.button("✅ Yes, save", key=f"confirm_save_yes_{filament['id']}"):
                                            current_remaining = float(filament.get('remainingWeight', 0) or 0)
                                            new_remaining = float(_pending.get('remainingWeight', current_remaining) or current_remaining)
                                            remaining_changed = abs(new_remaining - current_remaining) > 1e-9

                                            metadata_changed = any(
                                                [
                                                    str(_pending.get('brand', '')) != str(filament.get('brand', '')),
                                                    str(_pending.get('color', '')) != str(filament.get('color', '')),
                                                    str(_pending.get('material', '')) != str(filament.get('material', '')),
                                                    abs(float(_pending.get('weight', 0) or 0) - float(filament.get('weight', 0) or 0)) > 1e-9,
                                                    abs(float(_pending.get('diameter', 0) or 0) - float(filament.get('diameter', 0) or 0)) > 1e-9,
                                                    abs(float(_pending.get('cost', 0) or 0) - float(filament.get('cost', 0) or 0)) > 1e-9,
                                                    str(_pending.get('notes', '')) != str(filament.get('notes', '')),
                                                ]
                                            )

                                            if remaining_changed and metadata_changed:
                                                success = False
                                                error = "For now, submit quantity changes separately from metadata edits."
                                            elif remaining_changed:
                                                success, error, _ = _propose_change(
                                                    'edit_quantity',
                                                    str(filament.get('id', '')),
                                                    {'newRemainingWeight': new_remaining},
                                                )
                                            else:
                                                success, error, _ = _api_mutation(
                                                    "PUT",
                                                    f"/api/filaments/{filament['id']}",
                                                    payload=_pending,
                                                )

                                            st.session_state.pop(_confirm_save_key, None)
                                            st.session_state.pop(_pending_save_key, None)
                                            if success:
                                                st.session_state[editing_key] = False
                                                st.session_state.pop(EDITING_SPOOL_ID_STATE_KEY, None)
                                                if remaining_changed:
                                                    st.success("✅ Quantity change request submitted for admin approval")
                                                    rerun_preserving_inventory_view(
                                                        group_id=group_id,
                                                        bundle_group_id=bundle_group_id,
                                                        item_id=str(_fid),
                                                        message="Refreshing dashboard...",
                                                        clear_cache=True,
                                                    )
                                                else:
                                                    rerun_preserving_inventory_view(
                                                        group_id=group_id,
                                                        bundle_group_id=bundle_group_id,
                                                        item_id=str(_fid),
                                                        message="Saving filament updates...",
                                                        clear_cache=True,
                                                    )
                                            else:
                                                st.error(f"❌ {error}")
                                    with _save_no_col:
                                        if st.button("❌ Cancel save", key=f"confirm_save_no_{filament['id']}"):
                                            st.session_state.pop(_confirm_save_key, None)
                                            st.session_state.pop(_pending_save_key, None)
                                            rerun_preserving_inventory_view(
                                                group_id=group_id,
                                                bundle_group_id=bundle_group_id,
                                                item_id=str(_fid),
                                            )

                            else:
                                row_info, row_bar, row_btns = st.columns([3, 4, 3])
                                with row_info:
                                    low_badge = " ⚠️" if is_low_stock else ""
                                    st.markdown(f"**{spool_label}**{low_badge}")
                                    render_value_chips("Colors", colors)
                                    render_value_chips("Brand" if len(brands) == 1 else "Brands", brands)
                                    st.caption(f"{filament['diameter']}mm")
                                    if notes_text:
                                        st.caption(notes_text)
                                with row_bar:
                                    st.progress(remaining_pct / 100)
                                    st.caption(
                                        f"{filament['remainingWeight']:.0f}g / {filament['weight']:.0f}g"
                                        f"  ({remaining_pct:.1f}%)"
                                    )
                                with row_btns:
                                    if not _is_logged_in():
                                        st.caption("Login to edit")
                                    else:
                                        _b1, _b2, _b3 = st.columns(3)
                                        with _b1:
                                            if st.button("✏️", key=f"edit_{_fid}", help="Edit bundle details"):
                                                st.session_state[editing_key] = True
                                                st.session_state[EDITING_SPOOL_ID_STATE_KEY] = str(_fid)
                                                rerun_preserving_inventory_view(
                                                    group_id=group_id,
                                                    bundle_group_id=bundle_group_id,
                                                    item_id=str(_fid),
                                                )
                                        with _b2:
                                            if is_archived:
                                                if st.button("↻", key=f"unarchive_{_fid}", help="Restore bundle"):
                                                    st.session_state[f'confirm_restore_{_fid}'] = True
                                                    rerun_preserving_inventory_view(
                                                        group_id=group_id,
                                                        bundle_group_id=bundle_group_id,
                                                        item_id=str(_fid),
                                                    )
                                            else:
                                                if filament['remainingWeight'] <= 0:
                                                    if st.button("📦", key=f"archive_{_fid}", help="Request archive"):
                                                        st.session_state[f'confirm_archive_{_fid}'] = True
                                                        rerun_preserving_inventory_view(
                                                            group_id=group_id,
                                                            bundle_group_id=bundle_group_id,
                                                            item_id=str(_fid),
                                                        )
                                                else:
                                                    if st.button("✅", key=f"finish_{_fid}", help="Request mark finished"):
                                                        st.session_state[f'confirm_finish_{_fid}'] = True
                                                        rerun_preserving_inventory_view(
                                                            group_id=group_id,
                                                            bundle_group_id=bundle_group_id,
                                                            item_id=str(_fid),
                                                        )
                                        with _b3:
                                            if st.button("🗑️", key=f"delete_{_fid}", help="Request delete"):
                                                st.session_state[f'confirm_delete_{_fid}'] = True
                                                st.session_state[PENDING_DELETE_SPOOL_ID_STATE_KEY] = str(_fid)
                                                rerun_preserving_inventory_view(
                                                    group_id=group_id,
                                                    bundle_group_id=bundle_group_id,
                                                    item_id=str(_fid),
                                                )

                                if st.session_state.get(f'confirm_delete_{_fid}'):
                                    st.warning(f"⚠️ Permanently delete {_label}? This cannot be undone.")
                                    _d_yes, _d_no = st.columns(2)
                                    with _d_yes:
                                        if st.button("✅ Yes, delete", key=f"confirm_delete_yes_{_fid}"):
                                            success, error, _ = _propose_change('delete_item', str(_fid))
                                            st.session_state.pop(f'confirm_delete_{_fid}', None)
                                            st.session_state.pop(PENDING_DELETE_SPOOL_ID_STATE_KEY, None)
                                            if success:
                                                st.success("✅ Delete request submitted for admin approval")
                                            else:
                                                st.error(f"❌ {error}")
                                    with _d_no:
                                        if st.button("❌ Cancel", key=f"confirm_delete_no_{_fid}"):
                                            st.session_state.pop(f'confirm_delete_{_fid}', None)
                                            st.session_state.pop(PENDING_DELETE_SPOOL_ID_STATE_KEY, None)
                                            rerun_preserving_inventory_view(
                                                group_id=group_id,
                                                bundle_group_id=bundle_group_id,
                                                item_id=str(_fid),
                                            )
                                elif st.session_state.get(f'confirm_archive_{_fid}'):
                                    st.warning(f"⚠️ Archive {_label}?")
                                    _a_yes, _a_no = st.columns(2)
                                    with _a_yes:
                                        if st.button("✅ Yes, archive", key=f"confirm_archive_yes_{_fid}"):
                                            success, error, _ = _propose_change('archive_item', str(_fid))
                                            st.session_state.pop(f'confirm_archive_{_fid}', None)
                                            if success:
                                                st.success("✅ Archive request submitted for admin approval")
                                            else:
                                                st.error(f"❌ {error}")
                                    with _a_no:
                                        if st.button("❌ Cancel", key=f"confirm_archive_no_{_fid}"):
                                            st.session_state.pop(f'confirm_archive_{_fid}', None)
                                            rerun_preserving_inventory_view(
                                                group_id=group_id,
                                                bundle_group_id=bundle_group_id,
                                                item_id=str(_fid),
                                            )
                                elif st.session_state.get(f'confirm_finish_{_fid}'):
                                    st.warning(f"⚠️ Mark {_label} as consumed/finished?")
                                    _f_yes, _f_no = st.columns(2)
                                    with _f_yes:
                                        if st.button("✅ Yes, mark finished", key=f"confirm_finish_yes_{_fid}"):
                                            success, error, _ = _propose_change('mark_consumed', str(_fid))
                                            st.session_state.pop(f'confirm_finish_{_fid}', None)
                                            if success:
                                                st.success("✅ Consumed request submitted for admin approval")
                                            else:
                                                st.error(f"❌ {error}")
                                    with _f_no:
                                        if st.button("❌ Cancel", key=f"confirm_finish_no_{_fid}"):
                                            st.session_state.pop(f'confirm_finish_{_fid}', None)
                                            rerun_preserving_inventory_view(
                                                group_id=group_id,
                                                bundle_group_id=bundle_group_id,
                                                item_id=str(_fid),
                                            )
                                elif st.session_state.get(f'confirm_restore_{_fid}'):
                                    st.warning(f"⚠️ Restore {_label} to active inventory?")
                                    _r_yes, _r_no = st.columns(2)
                                    with _r_yes:
                                        if st.button("✅ Yes, restore", key=f"confirm_restore_yes_{_fid}"):
                                            success, error, _ = _api_mutation("POST", f"/api/filaments/{_fid}/unarchive")
                                            st.session_state.pop(f'confirm_restore_{_fid}', None)
                                            if success:
                                                rerun_preserving_inventory_view(
                                                    group_id=group_id,
                                                    bundle_group_id=bundle_group_id,
                                                    item_id=str(_fid),
                                                    message="Restoring archived bundle...",
                                                    clear_cache=True,
                                                )
                                            else:
                                                st.error(f"❌ {error}")
                                    with _r_no:
                                        if st.button("❌ Cancel", key=f"confirm_restore_no_{_fid}"):
                                            st.session_state.pop(f'confirm_restore_{_fid}', None)
                                            rerun_preserving_inventory_view(
                                                group_id=group_id,
                                                bundle_group_id=bundle_group_id,
                                                item_id=str(_fid),
                                            )

                                render_split_preview(filament, bundle_group_id=bundle_group_id)

                                if is_archived:
                                    st.caption(f"📦 Archived {filament.get('archivedAt', 'Unknown')[:10]}")

                            if spool_index < len(subgroup_filaments):
                                st.divider()

    # Add new filament section
    can_mutate = _is_logged_in()
    if not can_mutate:
        st.info("Login to add filaments or submit change requests")

    if st.session_state.get('confirm_add'):
        _pending_add = st.session_state.get('pending_add_payload', {})
        st.info(
            f"➕ Confirm adding: **{_pending_add.get('brand', '')} {_pending_add.get('color', '')}** "
            f"({_pending_add.get('material', '')}, {_pending_add.get('weight', 0):.0f}g)"
        )
        _add_yes_col, _add_no_col = st.columns(2)
        with _add_yes_col:
            if st.button("✅ Yes, add filament", key="confirm_add_yes"):
                success, error, _ = _api_mutation("POST", "/api/filaments", payload=_pending_add)
                st.session_state.pop('confirm_add', None)
                st.session_state.pop('pending_add_payload', None)
                if success:
                    st.success("✅ Filament stock saved successfully!")
                    rerun_with_loader("Adding new filament...", clear_cache=True)
                else:
                    st.error(f"❌ {error}")
        with _add_no_col:
            if st.button("❌ Cancel", key="confirm_add_no"):
                st.session_state.pop('confirm_add', None)
                st.session_state.pop('pending_add_payload', None)
                st.rerun()
    st.header("➕ Add Filament Stock")
    
    with st.form("add_filament_form"):
        col1, col2, col3 = st.columns(3)
        
        with col1:
            new_brand = st.text_input("Brand *", "")
            new_material = st.selectbox("Material *", ["PLA", "ABS", "PETG", "TPU", "ASA", "Other"])
            new_color = st.text_input("Color *", "")
        
        with col2:
            new_weight = st.number_input("Original Weight (g) *", min_value=1, value=1000)
            new_remaining = st.number_input("Remaining Weight (g) *", min_value=0, value=1000, max_value=new_weight)
            new_diameter = st.selectbox("Diameter (mm) *", [1.75, 2.85, 3.0])
        
        with col3:
            new_cost = st.number_input("Cost ($)", min_value=0.0, value=19.95, step=0.01)
            new_purchase_date = st.date_input("Purchase Date")
            new_notes = st.text_area("Notes")
        
        submitted = st.form_submit_button("➕ Add Filament", disabled=not can_mutate)
        
        if submitted:
            if not can_mutate:
                st.error("❌ Please login first")
            elif new_brand and new_material and new_color:
                st.session_state['pending_add_payload'] = {
                    'brand': new_brand,
                    'material': new_material,
                    'color': new_color,
                    'weight': float(new_weight),
                    'remainingWeight': float(new_remaining),
                    'diameter': float(new_diameter),
                    'purchaseDate': str(new_purchase_date),
                    'cost': float(new_cost),
                    'notes': new_notes,
                }
                st.session_state['confirm_add'] = True
                st.rerun()
            else:
                st.error("❌ Please fill in all required fields (marked with *)")

    render_pending_inventory_scroll_restore()

if __name__ == "__main__":
    main()
