import streamlit as st


def selected_session(state_key: str) -> int | None:
    if "session" in st.query_params:
        try:
            session_id = int(st.query_params["session"])
        except ValueError:
            return None
        if session_id <= 0 or session_id >= 2**63:
            return None
        st.session_state[state_key] = session_id
        return session_id

    session_id = st.session_state.get(state_key)
    if session_id is not None:
        st.query_params["session"] = str(session_id)
    return session_id
