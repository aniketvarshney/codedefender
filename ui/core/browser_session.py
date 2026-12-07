from pathlib import Path

import streamlit.components.v1 as components


browser_session = components.declare_component(
    "codedefender_browser_session",
    path=str(Path(__file__).with_name("session_storage")),
)
