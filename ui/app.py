import streamlit as st

from core.api_client import ApiError, api_request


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
    except ApiError:
        st.session_state.access_token = None
        st.session_state.user = None
        st.session_state.notice = (
            "Your session expired. Please sign in again."
        )


restore_user()

if not st.session_state.access_token:
    # Logged-out users only see the login/register page.
    pages = [
        st.Page(
            "pages/login.py",
            title="Sign in",
            icon="🔐",
            default=True,
        )
    ]

else:
    with st.sidebar:
        st.title("🛡️ CodeDefender")
        st.caption("AI Technical Interview Coach")
        st.divider()

        user = st.session_state.user or {}
        st.caption(user.get("email", "Authenticated user"))

        if st.button("Sign out", use_container_width=True):
            st.session_state.access_token = None
            st.session_state.user = None
            st.session_state.active_session_id = None
            st.session_state.active_report_session_id = None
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

selected_page = st.navigation(pages)
selected_page.run()