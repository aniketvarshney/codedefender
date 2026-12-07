import streamlit as st

from core.api_client import ApiError, api_request


# ---------------------------------------------------------
# 1. Page heading and authentication check
# ---------------------------------------------------------

st.title("New interview")

st.write(
    "Choose a public GitHub repository for your practice session."
)

if not st.session_state.get("access_token"):
    st.warning("Please sign in first.")
    st.stop()


# ---------------------------------------------------------
# 2. Repository and interview configuration form
# ---------------------------------------------------------

with st.form("repository_form"):
    repository_url = st.text_input(
        "GitHub repository URL",
        placeholder="https://github.com/owner/repository",
    ).strip()

    col1, col2 = st.columns(2)

    with col1:
        difficulty = st.selectbox(
            "Difficulty",
            ["junior", "intermediate", "advanced"],
            index=1,
        )

    with col2:
        focus = st.selectbox(
            "Interview focus",
            [
                "code",
                "python",
                "backend",
                "architecture",
                "testing",
                "mixed",
            ],
            index=5,
        )

    max_questions = st.selectbox(
        "Number of questions",
        [3, 5, 8, 10],
        index=1,
    )

    submitted = st.form_submit_button(
        "Preview repository",
        use_container_width=True,
    )


# ---------------------------------------------------------
# 3. Preview the GitHub repository
# ---------------------------------------------------------

if submitted:
    if not repository_url:
        st.error("Enter a GitHub repository URL.")

    else:
        try:
            with st.spinner("Analyzing repository..."):
                preview = api_request(
                    "POST",
                    "/interviews/preview",
                    json_data={
                        "github_url": repository_url,
                        "difficulty": difficulty,
                        "focus": focus,
                    },
                )

            if not isinstance(preview, dict):
                raise ApiError(
                    "The repository preview response was invalid."
                )

            # Save the preview and the configuration used to create it.
            st.session_state.preview_data = preview

            st.session_state.interview_draft = {
                "github_url": repository_url,
                "difficulty": difficulty,
                "focus": focus,
                "max_questions": max_questions,
            }

            st.success("Repository preview loaded successfully.")

        except ApiError as exc:
            # Do not show an old preview after a failed request.
            st.session_state.pop("preview_data", None)
            st.session_state.pop("interview_draft", None)

            st.error(str(exc))


# ---------------------------------------------------------
# 4. Display preview details
# ---------------------------------------------------------

preview = st.session_state.get("preview_data")

if isinstance(preview, dict):
    draft = st.session_state.get("interview_draft", {})

    st.divider()
    st.subheader("Repository preview")

    owner = preview.get("owner")
    repo_name = preview.get("repo_name")

    if owner and repo_name:
        st.markdown(f"**Repository:** {owner}/{repo_name}")
    else:
        st.markdown(
            f"**Repository:** {draft.get('github_url', 'Unknown')}"
        )

    if preview.get("commit_sha"):
        st.caption(
            f"Commit: {preview['commit_sha']}"
        )

    # Display additional fields returned by the backend.
    with st.expander("View preview details"):
        st.json(preview)

    st.markdown("### Interview settings")

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Difficulty",
        draft.get("difficulty", "N/A").title(),
    )

    col2.metric(
        "Focus",
        draft.get("focus", "N/A").title(),
    )

    col3.metric(
        "Questions",
        draft.get("max_questions", 5),
    )

    st.info(
        "The interview will use source-code evidence selected "
        "by the CodeDefender backend."
    )


    # -----------------------------------------------------
    # 5. Start the interview
    # -----------------------------------------------------

    if st.button(
        "Start interview",
        type="primary",
        use_container_width=True,
    ):
        try:
            with st.spinner("Preparing your interview..."):
                result = api_request(
                    "POST",
                    "/interviews/start",
                    json_data={
                        "github_url": draft["github_url"],
                        "difficulty": draft["difficulty"],
                        "focus": draft["focus"],
                        "max_questions": draft["max_questions"],
                    },
                )

            if not isinstance(result, dict):
                raise ApiError(
                    "The interview-start response was invalid."
                )

            # Support common response formats.
            session_data = result.get("session")

            if not isinstance(session_data, dict):
                session_data = {}

            session_id = (
                result.get("session_id")
                or result.get("id")
                or session_data.get("session_id")
                or session_data.get("id")
            )

            if session_id is None:
                with st.expander("Inspect start response"):
                    st.json(result)

                st.error(
                    "The backend did not return a recognized session ID. "
                    "Inspect the response before continuing."
                )

            else:
                st.session_state.active_session_id = session_id
                st.session_state.active_report_session_id = None
                st.session_state.current_question_data = result

                # Clear stale evaluation data from any previous interview.
                st.session_state.pop("last_answer_result", None)

                st.session_state.notice = (
                    "Interview started successfully."
                )

                # Open the separate interview workspace page.
                st.switch_page("pages/interview.py")

        except ApiError as exc:
            st.error(str(exc))