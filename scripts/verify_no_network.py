"""Run a complete scan and report render while socket connections are blocked."""

from __future__ import annotations

import json
import socket
import tempfile
from pathlib import Path
from typing import NoReturn
from unittest.mock import patch

import yaml

from dataready.application import scan_project
from dataready.reporting import render_scan_product


def _deny_network(*args: object, **kwargs: object) -> NoReturn:
    raise AssertionError("DataReady attempted a runtime network connection")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="dataready-offline-") as temporary:
        root = Path(temporary)
        data = root / "data.csv"
        data.write_text(
            "id,feature,target\n" + "\n".join(f"S-{i:04d},{i % 17},{i % 2}" for i in range(200)),
            encoding="utf-8",
        )
        config = root / "dataready.yaml"
        config.write_text(
            yaml.safe_dump(
                {
                    "schema_version": "1.0",
                    "project_name": "offline-verification",
                    "project_slug": "offline-verification",
                    "task_type": "classification",
                    "dataset_mode": "single",
                    "scan_mode": "standard",
                    "output_dir": str(root / "output"),
                    "datasets": {
                        "primary": {
                            "role": "primary",
                            "path": str(data),
                            "format": "csv",
                            "encoding": "utf-8",
                            "delimiter": ",",
                        }
                    },
                    "column_roles": {"target": "target", "ids": ["id"]},
                    "report": {"include_charts": True},
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        with (
            patch.object(socket, "create_connection", _deny_network),
            patch.object(socket.socket, "connect", _deny_network),
            patch.object(socket.socket, "connect_ex", _deny_network),
        ):
            product = scan_project(config)
            run_dir = render_scan_product(product)
        print(json.dumps({"ok": True, "run_dir": str(run_dir)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
