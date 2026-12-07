import streamlit as st

from core.api_client import ApiError, api_request


st.title("Dashboard")
st.write(
    "Track your interview practice and continue working "
    "on your repositories."
)

token = st.session_state.get("access_token")

if not token:
    st.warning("Please sign in first.")
    st.stop()

try:
    # Fetch the overall count and the number of completed sessions.
    all_data = api_request(
        "GET",
        "/interviews",
        params={"page": 1, "page_size": 5},
    )

    completed_data = api_request(
        "GET",
        "/interviews",
        params={
            "page": 1,
            "page_size": 1,
            "status": "completed",
        },
    )

    progress_data = api_request(
        "GET",
        "/interviews",
        params={
            "page": 1,
            "page_size": 1,
            "status": "in_progress",
        },
    )

except ApiError as exc:
    st.error(str(exc))
    st.stop()

items = all_data.get("items", [])

total = int(all_data.get("total", 0) or 0)
completed = int(completed_data.get("total", 0) or 0)
in_progress = int(progress_data.get("total", 0) or 0)

answered = sum(
    int(item.get("questions_answered", 0) or 0)
    for item in items
    if isinstance(item, dict)
)

col1, col2, col3, col4 = st.columns(4)

col1.metric("Total interviews", total)
col2.metric("Completed", completed)
col3.metric("In progress", in_progress)
col4.metric(
    "Questions answered",
    answered,
    help="Count from the latest five loaded sessions.",
)

st.divider()

left, right = st.columns([3, 1])

with left:
    st.subheader("Recent interviews")

with right:
    if st.button("＋ New interview", use_container_width=True):
        st.switch_page("pages/new_interview.py")

if not items:
    st.info(
        "No interviews yet. Start with a public Python repository."
    )

else:
    for item in items:
        with st.container(border=True):
            c1, c2, c3, action = st.columns([3, 1, 1, 1])

            with c1:
                name = (
                    f"{item.get('owner')}/{item.get('repo_name')}"
                    if item.get("owner") and item.get("repo_name")
                    else item.get("repository_url", "Unknown repository")
                )

                st.markdown(f"**{name}**")
                st.caption(
                    f"{item.get('difficulty', 'N/A')} · "
                    f"{item.get('focus', 'N/A')}"
                )

            with c2:
                st.write(
                    str(item.get("status", "unknown"))
                    .replace("_", " ")
                    .title()
                )

            with c3:
                st.write(
                    f"{item.get('questions_answered', 0)} answered"
                )

            with action:
                session_id = item.get("session_id")
                if (
                    session_id is not None
                    and item.get("status") == "completed"
                    and st.button(
                        "View report",
                        key=f"dashboard_report_{session_id}",
                        use_container_width=True,
                    )
                ):
                    st.session_state.active_report_session_id = session_id
                    st.switch_page("pages/report.py")

                if (
                    session_id is not None
                    and item.get("status") == "in_progress"
                    and st.button(
                        "Resume",
                        key=f"dashboard_resume_{session_id}",
                        use_container_width=True,
                    )
                ):
                    st.session_state.active_session_id = session_id
                    st.session_state.last_answer_result = None
                    st.switch_page("pages/interview.py")
