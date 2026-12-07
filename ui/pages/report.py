import streamlit as st

from core.api_client import ApiError, api_request
from core.session_route import selected_session


# =========================================================
# 1. Page setup and authentication
# =========================================================

st.title("Study report")

if not st.session_state.get("access_token"):
    st.warning("Please sign in first.")
    st.stop()

session_id = selected_session("active_report_session_id")

if session_id is None:
    st.info(
        "Choose a completed interview from Interview history "
        "to view its study report."
    )

    if st.button("Open interview history"):
        st.switch_page("pages/history.py")

    st.stop()


# =========================================================
# 2. Load the report
# =========================================================

cached_session_id = st.session_state.get(
    "study_report_session_id"
)
cached_report = st.session_state.get("study_report_data")

if (
    cached_session_id != session_id
    or not isinstance(cached_report, dict)
):
    try:
        with st.spinner("Loading your study report..."):
            report_data = api_request(
                "POST",
                f"/interviews/{session_id}/report",
            )

        if not isinstance(report_data, dict):
            raise ApiError(
                "The backend returned an invalid report response."
            )

        st.session_state.study_report_session_id = session_id
        st.session_state.study_report_data = report_data

    except ApiError as exc:
        st.error(str(exc))
        st.info(
            "Complete the interview before requesting its report. "
            "If it is already completed, check the backend logs."
        )

        if st.button("Back to interview history"):
            st.switch_page("pages/history.py")

        st.stop()

report = st.session_state.study_report_data


# =========================================================
# 3. Report heading and regeneration
# =========================================================

st.caption(
    f"Repository: {report.get('repository_url', 'Not available')}"
)

header_col, action_col = st.columns([3, 1])

with header_col:
    st.subheader("Your interview performance")

with action_col:
    if st.button(
        "Regenerate report",
        use_container_width=True,
        help="Generate a fresh report from your saved answers.",
    ):
        try:
            with st.spinner("Regenerating your report..."):
                updated_report = api_request(
                    "POST",
                    f"/interviews/{session_id}/report",
                    params={"regenerate": True},
                )

            if not isinstance(updated_report, dict):
                raise ApiError(
                    "The backend returned an invalid report response."
                )

            st.session_state.study_report_session_id = session_id
            st.session_state.study_report_data = updated_report

            st.rerun()

        except ApiError as exc:
            st.error(str(exc))


# =========================================================
# 4. Overall performance
# =========================================================

overall_score = report.get("overall_score")
questions_answered = report.get("questions_answered")

col1, col2, col3 = st.columns(3)

with col1:
    if overall_score is not None:
        st.metric("Overall score", f"{overall_score}/5")
    else:
        st.metric("Overall score", "N/A")

with col2:
    st.metric(
        "Questions answered",
        questions_answered
        if questions_answered is not None
        else "N/A",
    )

with col3:
    st.metric(
        "Session ID",
        report.get("session_id", session_id),
    )

if report.get("report_generated_at"):
    st.caption(
        f"Report generated: {report['report_generated_at']}"
    )


# =========================================================
# 5. Summary
# =========================================================

st.divider()
st.header("Interview summary")

summary = report.get("summary")

if isinstance(summary, str) and summary.strip():
    st.write(summary)
else:
    st.info("No summary was returned.")


# =========================================================
# 6. Rubric averages
# =========================================================

st.divider()
st.header("Evaluation rubric")

rubric_averages = report.get("rubric_averages", {})

rubric_labels = {
    "technical_correctness": "Technical correctness",
    "reasoning": "Reasoning",
    "code_specificity": "Code specificity",
    "tradeoff_awareness": "Trade-off awareness",
}


def parse_score(value) -> float | None:
    """Convert a score to a valid number between zero and five."""

    try:
        score = float(value)
    except (TypeError, ValueError):
        return None

    if not 0 <= score <= 5:
        return None

    return score


if isinstance(rubric_averages, dict) and rubric_averages:
    rubric_columns = st.columns(2)

    for index, (key, label) in enumerate(rubric_labels.items()):
        score = parse_score(rubric_averages.get(key))

        if score is None:
            continue

        with rubric_columns[index % 2]:
            st.markdown(f"**{label}**")
            st.progress(score / 5)
            st.caption(f"{score:.2f} / 5")

else:
    st.info("Rubric averages are not available.")


# =========================================================
# 7. Strengths and development areas
# =========================================================

st.divider()

left_col, right_col = st.columns(2)

strengths = report.get("strengths", [])
development_areas = report.get("development_areas", [])

with left_col:
    st.subheader("Your strengths")

    if isinstance(strengths, list) and strengths:
        for item in strengths:
            st.markdown(f"- {item}")
    else:
        st.info("No strengths were returned.")

with right_col:
    st.subheader("Areas to improve")

    if isinstance(development_areas, list) and development_areas:
        for item in development_areas:
            st.markdown(f"- {item}")
    else:
        st.info("No development areas were returned.")


# =========================================================
# 8. Personalized study plan
# =========================================================

st.divider()
st.header("Your personalized study plan")

study_plan = report.get("study_plan", [])

if isinstance(study_plan, list) and study_plan:
    for index, item in enumerate(study_plan, start=1):
        with st.container(border=True):
            # Handle older reports that contain plain strings.
            if isinstance(item, str):
                st.markdown(f"### {index}. {item}")
                continue

            if not isinstance(item, dict):
                continue

            topic = item.get(
                "topic",
                item.get("title", "Practice topic"),
            )

            st.markdown(f"### {index}. {topic}")

            priority = item.get("priority")
            if priority:
                st.caption(f"Priority: {priority}")

            reason = item.get("reason")
            if reason:
                st.write(reason)

            learning_actions = item.get("learning_actions", [])

            if isinstance(learning_actions, list) and learning_actions:
                st.markdown("**Learning actions**")

                for action in learning_actions:
                    st.markdown(f"- {action}")

            practice_task = item.get("practice_task")

            if practice_task:
                st.markdown("**Practice task**")
                st.write(practice_task)

            success_criterion = item.get("success_criterion")

            if success_criterion:
                st.markdown("**Success criterion**")
                st.write(success_criterion)

else:
    st.info("No study-plan items were returned.")


# =========================================================
# 9. Evaluation limitations
# =========================================================

limitations = report.get("evaluation_limitations")

if limitations:
    st.divider()
    st.subheader("Evaluation limitations")
    st.info(str(limitations))


# =========================================================
# 10. Navigation
# =========================================================

st.divider()

col_history, col_new = st.columns(2)

with col_history:
    if st.button(
        "Back to interview history",
        use_container_width=True,
    ):
        st.switch_page("pages/history.py")

with col_new:
    if st.button(
        "Start another interview",
        use_container_width=True,
    ):
        st.session_state.active_session_id = None
        st.session_state.active_report_session_id = None
        st.session_state.pop("study_report_data", None)
        st.session_state.pop("study_report_session_id", None)

        st.switch_page("pages/new_interview.py")