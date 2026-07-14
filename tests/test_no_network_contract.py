"""Runtime preflight must not initiate network connections."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any

import pytest

from dataready.application import scan_project
from dataready.preflight import inspect_file
from dataready.reporting import render_scan_product
from tests.conftest import project_payload, write_yaml


def test_preflight_works_with_network_connect_blocked(
    csv_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def deny_network(*args: Any, **kwargs: Any) -> None:
        pytest.fail("preflight attempted a network connection")

    monkeypatch.setattr(socket, "create_connection", deny_network)
    monkeypatch.setattr(socket.socket, "connect", deny_network)

    report = inspect_file(csv_path)

    assert report.results[0].rows == 2


def test_complete_scan_and_report_work_with_network_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = tmp_path / "data.csv"
    data.write_text(
        "id,feature,target\n" + "\n".join(f"S-{i},{i % 7},{i % 2}" for i in range(120)),
        encoding="utf-8",
    )
    payload = project_payload(data.name)
    payload["output_dir"] = "output"
    config = write_yaml(tmp_path / "dataready.yaml", payload)

    def deny_network(*args: Any, **kwargs: Any) -> None:
        pytest.fail("scan attempted a network connection")

    monkeypatch.setattr(socket, "create_connection", deny_network)
    monkeypatch.setattr(socket.socket, "connect", deny_network)
    monkeypatch.setattr(socket.socket, "connect_ex", deny_network)

    run_dir = render_scan_product(scan_project(config))

    assert (run_dir / "report.html").is_file()
