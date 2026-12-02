"""Exercise the profile selector through the same upload and form as a user."""
import pytest


def test_switching_upload_profile_reparses_log_and_clears_previous_report():
    testing = pytest.importorskip("streamlit.testing.v1")
    app = testing.AppTest.from_string("""
from io import BytesIO
from unittest.mock import patch
from frontend.agent_app import render_agent_workbench

upload = BytesIO(b"2026-01-02T03:04:05Z demo: login successful for reviewer")
upload.name = "sample.log"
with patch("frontend.agent_app.st.file_uploader", return_value=upload):
    render_agent_workbench()
""", default_timeout=20).run()
    app.radio(key="agent_source").set_value("上传日志").run()
    assert not app.exception
    assert app.dataframe[0].value.iloc[0]["event_type"] == "other"

    app.selectbox(key="agent_log_profile").set_value("auth_generic").run()
    assert not app.exception
    assert app.dataframe[0].value.iloc[0]["event_type"] == "auth_success"
    app.button[0].click().run()
    assert not app.exception
    assert "agent_result" in app.session_state
    assert any("通用认证日志" in text for text in app.session_state["agent_result"].limitations)

    app.selectbox(key="agent_log_profile").set_value("ssh_auth").run()
    assert not app.exception
    assert "agent_result" not in app.session_state
    assert app.dataframe[0].value.iloc[0]["event_type"] == "other"
