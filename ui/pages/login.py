import streamlit as st

from core.api_client import ApiError, api_request


st.title("🛡️ CodeDefender")
st.subheader("Know your code. Own your interview.")

st.write(
    "Practice technical interviews using real code from "
    "your public GitHub repositories."
)

st.divider()

mode = st.radio(
    "Account",
    ["Sign in", "Create account"],
    horizontal=True,
)

with st.form("login_form"):
    email = st.text_input(
        "Email address",
        placeholder="you@example.com",
    ).strip()

    password = st.text_input(
        "Password",
        type="password",
    )

    submitted = st.form_submit_button(
        "Continue",
        use_container_width=True,
    )

if submitted:
    if not email or not password:
        st.error("Enter both email and password.")

    else:
        try:
            if mode == "Create account":
                api_request(
                    "POST",
                    "/auth/register",
                    json_data={
                        "email": email,
                        "password": password,
                    },
                    token=None,
                )

            # FastAPI OAuth2 form login uses username=email.
            token_data = api_request(
                "POST",
                "/auth/token",
                form_data={
                    "username": email,
                    "password": password,
                },
                token=None,
            )

            token = token_data.get("access_token")

            if not token:
                raise ApiError(
                    "The API did not return an access token."
                )

            profile = api_request(
                "GET",
                "/auth/me",
                token=token,
            )

            # Save the token in this browser tab before showing the workspace.
            st.session_state.browser_session_action = "save"
            st.session_state.access_token = token
            st.session_state.user = profile
            st.session_state.notice = (
                "Welcome to CodeDefender."
            )

            st.rerun()

        except ApiError as exc:
            st.error(str(exc))

st.caption(
    "Your interview sessions and reports are stored by the backend."
)