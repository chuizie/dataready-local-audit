"""Streamlit pages render without bypassing the application service boundary."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_all_streamlit_pages_render_without_exception() -> None:
    app_path = Path(__file__).parents[1] / "src" / "dataready" / "ui" / "app.py"
    for page in ("首页", "输入", "任务上下文", "规则确认", "扫描进度", "结果"):
        app = AppTest.from_file(str(app_path))
        app.session_state.page = page
        app = app.run(timeout=30)
        assert not app.exception, page
        assert len(app.sidebar.radio) == 1
