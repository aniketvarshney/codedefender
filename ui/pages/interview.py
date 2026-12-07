import hashlib

import streamlit as st

from core.api_client import ApiError, api_request
from core.session_route import selected_session


# =========================================================
# 1. Page setup and authentication
# =========================================================

st.title("Interview workspace")

session_id = selected_session("active_session_id")

if not st.session_state.get("access_token"):
    st.warning("Please sign in first.")
    st.stop()

if session_id is None:
    st.info(
        "Start an interview or select an unfinished session "
        "from interview history."
    )

    if st.button("New interview"):
        st.switch_page("pages/new_interview.py")

    if st.button("Open interview history"):
        st.switch_page("pages/history.py")

    st.stop()


# =========================================================
# 2. Helper functions
# =========================================================

def get_question(data: dict) -> str:
    """Extract a question from the interview API response."""

    candidates = [
        data.get("current_question"),
        data.get("next_question"),
        data.get("first_question"),
        data.get("question"),
        data.get("current_turn"),
        data.get("next_turn"),
        data.get("turn"),
    ]

    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()

        if isinstance(candidate, dict):
            for key in ("question", "text", "prompt"):
                value = candidate.get(key)

                if isinstance(value, str) and value.strip():
                    return value.strip()

    return ""


def get_answer_widget_key(
    data: dict,
    session_id: int,
    question: str,
) -> str:
    """
    Generate a unique answer-widget key for each question.

    Prefer the persisted turn ID. Fall back to the turn number or
    a hash of the question when the ID is unavailable.
    """

    candidates = [
        data.get("current_question"),
        data.get("current_turn"),
        data.get("question"),
        data.get("turn"),
    ]

    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue

        turn_id = candidate.get("turn_id")

        if turn_id is None:
            turn_id = candidate.get("id")

        if turn_id is not None:
            return f"answer_{session_id}_turn_{turn_id}"

        turn_number = candidate.get("turn_number")

        if turn_number is not None:
            return f"answer_{session_id}_number_{turn_number}"

    # Fallback for API responses without a turn identifier.
    question_hash = hashlib.sha256(
        question.encode("utf-8")
    ).hexdigest()[:16]

    return f"answer_{session_id}_{question_hash}"


def get_session_status(data: dict) -> str:
    """Read status from the session or answer response."""

    status = (
        data.get("session_status")
        or data.get("status")
    )

    if not status and isinstance(data.get("session"), dict):
        session = data["session"]

        status = (
            session.get("session_status")
            or session.get("status")
        )

    return status.lower() if isinstance(status, str) else ""


def safe_integer(value) -> int | None:
    """Convert a value to an integer safely."""

    try:
        if value is None:
            return None

        return int(value)

    except (TypeError, ValueError):
        return None


# =========================================================
# 3. Load the active session
# =========================================================

try:
    session_data = api_request(
        "GET",
        f"/interviews/{session_id}",
    )

except ApiError as exc:
    st.error(str(exc))
    st.stop()

if not isinstance(session_data, dict):
    st.error("The backend returned an invalid session response.")
    st.stop()

if get_session_status(session_data) == "completed":
    st.session_state.active_report_session_id = session_id
    st.switch_page("pages/report.py")


# =========================================================
# 4. Display the current question
# =========================================================

question = get_question(session_data)

repository_name = (
    session_data.get("repo_name")
    or session_data.get("repository_url")
    or "Your repository"
)

st.caption(f"Repository: {repository_name}")

if session_data.get("difficulty"):
    st.caption(f"Difficulty: {session_data['difficulty']}")

if not question and get_session_status(session_data) == "in_progress" and session_data.get("questions_answered"):
    st.info("Your answer is saved. Continue to generate the next question.")
    if st.button("Retry next question", type="primary"):
        try:
            with st.spinner("Generating the next question..."):
                result = api_request(
                    "POST", f"/interviews/{session_id}/answers", json_data={}
                )
            st.session_state.last_answer_result = result
            st.rerun()
        except ApiError as exc:
            st.error(str(exc))
    st.stop()

if not question:
    st.warning(
        "The session loaded, but the current question "
        "was not found in the API response."
    )

    with st.expander("Inspect session response"):
        st.json(session_data)

    st.stop()

current_question = session_data.get("current_question")
if isinstance(current_question, dict):
    turn_number = safe_integer(current_question.get("turn_number"))
    max_questions = safe_integer(session_data.get("max_questions"))
    if turn_number and max_questions:
        st.caption(f"Question {turn_number} of {max_questions}")

st.subheader(question)
evidence = (
    current_question.get("evidence")
    if isinstance(current_question, dict)
    else None
)
excerpt = evidence.get("excerpt") if isinstance(evidence, dict) else None

is_experience_question = (
    isinstance(current_question, dict)
    and current_question.get("focus_area") == "Project experience"
)

if is_experience_question:
    st.caption("Answer from your own experience on this project.")
elif isinstance(excerpt, str) and excerpt.strip():
    with st.expander("Source code for this question", expanded=True):
        path = evidence.get("path")
        if path:
            start_line = evidence.get("start_line")
            end_line = evidence.get("end_line")
            location = f"{path}:{start_line}-{end_line}" if start_line and end_line else path
            st.caption(location)
        st.code(excerpt, language=None)
else:
    st.warning("The source excerpt is unavailable for this question.")

# IMPORTANT:
# Generate a different widget key for every question.
# The next question will therefore have a fresh, empty text area.
answer_widget_key = get_answer_widget_key(
    data=session_data,
    session_id=session_id,
    question=question,
)


# =========================================================
# 5. Submit an answer
# =========================================================

with st.form("answer_form"):
    answer = st.text_area(
        "Your answer",
        key=answer_widget_key,
        height=230,
        placeholder=(
            "Explain what the code does, your reasoning, "
            "and any relevant trade-offs..."
        ),
    )

    submitted = st.form_submit_button(
        "Submit answer",
        type="primary",
        use_container_width=True,
    )


if submitted:
    if not answer.strip():
        st.error("Enter an answer before submitting.")

    else:
        # Remove the previous evaluation before starting a new request.
        st.session_state.pop("last_answer_result", None)

        try:
            with st.spinner("Evaluating your answer..."):
                result = api_request(
                    "POST",
                    f"/interviews/{session_id}/answers",
                    json_data={
                        "answer": answer.strip(),
                    },
                )

            if not isinstance(result, dict):
                raise ApiError(
                    "The backend returned an invalid evaluation response."
                )

            st.session_state.last_answer_result = result

            session_status = get_session_status(result)

            if session_status == "completed":
                st.session_state.active_report_session_id = session_id

                st.session_state.pop(
                    "last_answer_result",
                    None,
                )

                st.session_state.notice = (
                    "Interview completed! Your study report is ready."
                )

                st.switch_page("pages/report.py")

            else:
                # The rerun fetches the next persisted question.
                # Its unique widget key gives it a fresh text area.
                st.rerun()

        except ApiError as exc:
            st.error(str(exc))
            st.info("If your answer was saved, reopen this interview to retry the next question.")


# =========================================================
# 6. Display the latest evaluation
# =========================================================

last_result = st.session_state.get("last_answer_result")

if isinstance(last_result, dict):
    st.divider()
    st.header("Your answer evaluation")

    st.caption(
        f"Feedback for question "
        f"{last_result.get('evaluated_turn_number', 'N/A')}"
    )

    # Overall score
    score = safe_integer(last_result.get("score"))

    if score is not None and 0 <= score <= 5:
        st.metric(
            label="Overall score",
            value=f"{score}/5",
        )

    # Rubric dimensions
    rubric = last_result.get("rubric", {})

    if isinstance(rubric, dict) and rubric:
        st.subheader("Evaluation rubric")

        rubric_labels = {
            "technical_correctness": "Technical correctness",
            "reasoning": "Reasoning",
            "code_specificity": "Code specificity",
            "tradeoff_awareness": "Trade-off awareness",
        }

        columns = st.columns(2)

        for index, (key, label) in enumerate(
            rubric_labels.items()
        ):
            value = safe_integer(rubric.get(key))

            if value is None or not 0 <= value <= 5:
                continue

            with columns[index % 2]:
                st.markdown(f"**{label}**")
                st.progress(value / 5)
                st.caption(f"{value}/5")

    # Interviewer feedback
    feedback = last_result.get("feedback")

    if isinstance(feedback, str) and feedback.strip():
        st.subheader("Interviewer feedback")
        st.info(feedback)

    # Strengths and gaps
    strengths = last_result.get("strengths", [])
    gaps = last_result.get("gaps", [])

    left, right = st.columns(2)

    with left:
        st.subheader("What you did well")

        if isinstance(strengths, list) and strengths:
            for item in strengths:
                st.markdown(f"- {item}")
        else:
            st.caption("No specific strengths were returned.")

    with right:
        st.subheader("Areas to improve")

        if isinstance(gaps, list) and gaps:
            for item in gaps:
                st.markdown(f"- {item}")
        else:
            st.caption("No specific gaps were returned.")

    # Interview progress
    questions_answered = safe_integer(
        last_result.get("questions_answered")
    )

    max_questions = safe_integer(
        last_result.get("max_questions")
    )

    if (
        questions_answered is not None
        and max_questions is not None
        and max_questions > 0
    ):
        st.subheader("Interview progress")

        progress = min(
            1.0,
            max(0.0, questions_answered / max_questions),
        )

        st.progress(progress)

        st.caption(
            f"{questions_answered} of "
            f"{max_questions} questions answered"
        )

    # Keep the complete response available for debugging.
    with st.expander("View technical response details"):
        st.json(last_result)


# =========================================================
# 7. Navigation
# =========================================================

st.divider()

left, right = st.columns(2)

with left:
    if st.button(
        "Back to interview history",
        use_container_width=True,
    ):
        st.switch_page("pages/history.py")

with right:
    if st.button(
        "Open study report",
        use_container_width=True,
    ):
        st.session_state.active_report_session_id = session_id
        st.switch_page("pages/report.py")