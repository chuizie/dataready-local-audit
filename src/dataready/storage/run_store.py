"""Exclusive output transactions for immutable scan runs."""

from __future__ import annotations

import re
import shutil
import warnings
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from dataready.errors import DataReadyError, ErrorCode
from dataready.security import resolve_output_path, slugify

RUN_ID_PATTERN = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$")


@dataclass(frozen=True, slots=True)
class RunDirectory:
    output_root: Path
    project_dir: Path
    final_path: Path
    staging_path: Path


class OutputTransaction:
    """Write a complete run in staging, then atomically publish once."""

    def __init__(
        self,
        *,
        output_dir: str | Path,
        base_dir: Path,
        project_slug: str,
        run_id: str,
        input_paths: tuple[Path, ...],
    ) -> None:
        if not RUN_ID_PATTERN.fullmatch(run_id):
            raise DataReadyError(
                ErrorCode.OUTPUT_PATH_INVALID,
                "运行标识格式无效。",
                "请由 ScanService 生成 run_id。",
            )
        output_root = resolve_output_path(
            output_dir,
            base_dir=base_dir,
            input_paths=input_paths,
        )
        safe_slug = slugify(project_slug)
        project_dir = output_root / safe_slug
        final_path = project_dir / run_id
        staging_path = project_dir / f".{run_id}.tmp-{uuid4().hex[:8]}"
        self.paths = RunDirectory(output_root, project_dir, final_path, staging_path)
        self._committed = False

    def __enter__(self) -> RunDirectory:
        try:
            self.paths.project_dir.mkdir(parents=True, exist_ok=True)
            if self.paths.final_path.exists():
                raise DataReadyError(
                    ErrorCode.OUTPUT_ALREADY_EXISTS,
                    "运行输出目录已存在，默认拒绝覆盖。",
                    "重新运行以生成新的 run_id。",
                    context={"run_id": self.paths.final_path.name},
                )
            self.paths.staging_path.mkdir(parents=False, exist_ok=False)
            for name in ("logs", "charts", "assets"):
                (self.paths.staging_path / name).mkdir()
        except DataReadyError:
            raise
        except OSError as exc:
            raise DataReadyError(
                ErrorCode.OUTPUT_PATH_INVALID,
                "无法创建运行输出目录。",
                "请检查输出目录权限和可用空间。",
                cause_type=type(exc).__name__,
            ) from exc
        return self.paths

    def commit(self) -> Path:
        try:
            if self.paths.final_path.exists():
                raise DataReadyError(
                    ErrorCode.OUTPUT_ALREADY_EXISTS,
                    "运行输出目录已存在，默认拒绝覆盖。",
                    "重新运行以生成新的 run_id。",
                )
            self.paths.staging_path.replace(self.paths.final_path)
        except DataReadyError:
            raise
        except OSError as exc:
            raise DataReadyError(
                ErrorCode.OUTPUT_PATH_INVALID,
                "发布运行输出失败。",
                "请检查输出目录权限后重新运行；旧的成功结果不会被覆盖。",
                cause_type=type(exc).__name__,
            ) from exc
        self._committed = True
        return self.paths.final_path

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        if self._committed or not self.paths.staging_path.exists():
            return
        try:
            staging = self.paths.staging_path.resolve(strict=True)
            project = self.paths.project_dir.resolve(strict=True)
            if staging.parent == project and staging.name.startswith("."):
                shutil.rmtree(staging)
        except OSError:
            warnings.warn(
                "DataReady could not remove an unpublished staging directory.",
                RuntimeWarning,
                stacklevel=2,
            )
