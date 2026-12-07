import streamlit as st

from core.api_client import ApiError, api_request
from core.browser_session import browser_session


st.set_page_config(
    page_title="CodeDefender",
    page_icon="🛡️",
    layout="wide",
)

# Initialize shared state once per Streamlit session.
defaults = {
    "access_token": None,
    "user": None,
    "active_session_id": None,
    "active_report_session_id": None,
    "notice": None,
    "browser_session_loaded": False,
    "browser_session_action": "read",
}

for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value


def restore_user() -> None:
    """Validate the current JWT with the backend."""

    token = st.session_state.access_token

    if not token:
        st.session_state.user = None
        return

    if st.session_state.user is not None:
        return

    try:
        st.session_state.user = api_request(
            "GET",
            "/auth/me",
            token=token,
        )
    except ApiError as exc:
        if exc.status_code != 401:
            st.error(f"Could not verify your session. {exc}")
            if st.button("Retry"):
                st.rerun()
            st.stop()
        st.session_state.browser_session_action = "clear"
        st.session_state.access_token = None
        st.session_state.user = None
        st.session_state.notice = (
            "Your session expired. Please sign in again."
        )
        st.rerun()


pages = {
    "Workspace": [
        st.Page(
            "pages/dashboard.py",
            title="Dashboard",
            icon="🏠",
            default=True,
        ),
        st.Page(
            "pages/new_interview.py",
            title="New interview",
            icon="➕",
        ),
        st.Page(
            "pages/interview.py",
            title="Interview workspace",
            icon="💬",
        ),
        st.Page(
            "pages/history.py",
            title="Interview history",
            icon="🕘",
        ),
        st.Page(
            "pages/report.py",
            title="Study report",
            icon="📊",
        ),
    ],
}

def show_login():
    from runpy import run_path
    from pathlib import Path

    run_path(str(Path(__file__).parent / "pages" / "login.py"))


signed_in = bool(st.session_state.access_token)
selected_page = st.navigation(pages, position="sidebar" if signed_in else "hidden")

action = st.session_state.browser_session_action
stored_session = browser_session(
    action=action,
    token=st.session_state.access_token if action == "save" else None,
    key="browser_session",
)

if action != "read":
    if not stored_session or stored_session.get("action") != action:
        st.stop()
    st.session_state.browser_session_action = "read"

if not st.session_state.browser_session_loaded:
    if stored_session is None:
        st.stop()
    st.session_state.browser_session_loaded = True
    st.session_state.access_token = stored_session.get("token")
    if st.session_state.access_token:
        st.rerun()

restore_user()

if st.session_state.access_token:
    st.logo(
        """
        <svg xmlns="http://www.w3.org/2000/svg" width="164" height="28"
             viewBox="0 0 164 28" role="img" aria-label="CodeDefender">
          <text x="1" y="20" font-size="19">&#x1F6E1;&#xFE0F;</text>
          <text x="32" y="20" font-family="sans-serif" font-size="17"
                font-weight="700" fill="#172037">CodeDefender</text>
        </svg>
        """.strip(),
    )
    st.markdown(
        """
        <style>
        [data-testid="stSidebarContent"] {
            display: flex;
            flex-direction: column;
        }
        [data-testid="stSidebarUserContent"] {
            margin-top: auto;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.divider()
        user = st.session_state.user or {}
        st.caption(user.get("email", "Authenticated user"))

        if st.button("Sign out", use_container_width=True):
            st.session_state.browser_session_action = "clear"
            st.session_state.access_token = None
            st.session_state.user = None
            st.session_state.active_session_id = None
            st.session_state.active_report_session_id = None
            st.rerun()

if st.session_state.access_token:
    selected_page.run()
else:
    show_login()
