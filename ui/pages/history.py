import streamlit as st

from core.api_client import ApiError, api_request


st.title("Interview history")
st.write("Review and manage your saved interview sessions.")

if not st.session_state.get("access_token"):
    st.warning("Please sign in first.")
    st.stop()

status_label = st.selectbox(
    "Filter by status",
    ["All", "In progress", "Completed"],
)

status_value = {
    "All": None,
    "In progress": "in_progress",
    "Completed": "completed",
}[status_label]

if "history_page" not in st.session_state:
    st.session_state.history_page = 1

if st.button("Refresh history"):
    st.session_state.history_page = 1

params = {
    "page": st.session_state.history_page,
    "page_size": 10,
}

if status_value:
    params["status"] = status_value

try:
    data = api_request(
        "GET",
        "/interviews",
        params=params,
    )
except ApiError as exc:
    st.error(str(exc))
    st.stop()

items = data.get("items", [])
total = int(data.get("total", 0) or 0)
total_pages = int(data.get("total_pages", 0) or 0)

st.caption(f"{total} matching sessions")

if not items:
    st.info("No sessions found for this filter.")

for item in items:
    session_id = item["session_id"]

    with st.container(border=True):
        left, middle, right = st.columns([3, 1, 1])

        with left:
            repository = (
                f"{item.get('owner', '')}/"
                f"{item.get('repo_name', '')}"
            ).strip("/")

            st.markdown(
                f"**{repository or item.get('repository_url', 'Unknown repository')}**"
            )

            st.caption(
                f"{item.get('difficulty', 'N/A')} · "
                f"{item.get('focus', 'N/A')} · "
                f"{str(item.get('status', 'unknown')).replace('_', ' ')}"
            )

            st.write(
                f"Questions answered: "
                f"{item.get('questions_answered', 0)}"
            )

        with middle:
            if item.get("status") == "completed":
                if st.button(
                    "View report",
                    key=f"report_{session_id}",
                ):
                    st.session_state.active_report_session_id = session_id
                    st.switch_page("pages/report.py")
            else:
                if st.button(
                    "Resume",
                    key=f"resume_{session_id}",
                ):
                    st.session_state.active_session_id = session_id
                    st.session_state.last_answer_result = None
                    st.switch_page("pages/interview.py")

        with right:
            if st.button(
                "Delete",
                key=f"delete_{session_id}",
            ):
                st.session_state.pending_delete_id = session_id
                st.rerun()

        if st.session_state.get("pending_delete_id") == session_id:
            st.warning("Delete this session and its saved answers?")

            confirm_col, cancel_col = st.columns(2)

            with confirm_col:
                if st.button(
                    "Confirm delete",
                    key=f"confirm_{session_id}",
                    type="primary",
                ):
                    try:
                        api_request(
                            "DELETE",
                            f"/interviews/{session_id}",
                        )

                        st.session_state.pending_delete_id = None
                        st.success("Interview deleted.")
                        st.rerun()

                    except ApiError as exc:
                        st.error(str(exc))

            with cancel_col:
                if st.button(
                    "Cancel",
                    key=f"cancel_{session_id}",
                ):
                    st.session_state.pending_delete_id = None
                    st.rerun()

st.divider()

previous_col, info_col, next_col = st.columns([1, 2, 1])

with previous_col:
    if st.button(
        "← Previous",
        disabled=st.session_state.history_page <= 1,
    ):
        st.session_state.history_page -= 1
        st.rerun()

with info_col:
    st.write(
        f"Page {st.session_state.history_page} "
        f"of {max(total_pages, 1)}"
    )

with next_col:
    if st.button(
        "Next →",
        disabled=total_pages == 0
        or st.session_state.history_page >= total_pages,
    ):
        st.session_state.history_page += 1
        st.rerun()