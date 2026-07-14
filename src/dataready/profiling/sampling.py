"""Deterministic sampling based on stable IDs or row/file hashes."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True, slots=True)
class StableSampler:
    """Select the same rows for the same input, configuration and seed."""

    random_seed: int = 42

    def sample_indices(
        self,
        frame: pd.DataFrame,
        *,
        count: int,
        file_hash: str,
        id_columns: list[str] | None = None,
    ) -> pd.Index:
        """Return deterministic original indices without mutating the frame."""

        if count <= 0 or frame.empty:
            return frame.index[:0]
        if count >= len(frame):
            return frame.index.copy()
        valid_ids = [column for column in (id_columns or []) if column in frame.columns]
        if valid_ids:
            keys = pd.util.hash_pandas_object(
                frame.loc[:, valid_ids],
                index=False,
                categorize=True,
            ).to_numpy(dtype=np.uint64)
        else:
            domain = int.from_bytes(
                hashlib.sha256(f"{file_hash}:{self.random_seed}".encode()).digest()[:8],
                "big",
            )
            position_hash = pd.util.hash_pandas_object(
                pd.Series(np.arange(len(frame), dtype=np.int64)),
                index=False,
            ).to_numpy(dtype=np.uint64)
            keys = position_hash ^ np.uint64(domain)
        seed_mix = np.uint64(self.random_seed & ((1 << 64) - 1))
        order = np.argsort(keys ^ seed_mix, kind="stable")[:count]
        return frame.index.take(order)

    def sample(
        self,
        frame: pd.DataFrame,
        *,
        count: int,
        file_hash: str,
        id_columns: list[str] | None = None,
    ) -> pd.DataFrame:
        """Return a detached deterministic sample."""

        indices = self.sample_indices(
            frame,
            count=count,
            file_hash=file_hash,
            id_columns=id_columns,
        )
        return frame.loc[indices].copy(deep=True)
