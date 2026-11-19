"""Configurable data locations.

Every path comes from an environment variable so that no username or remote
path is hardcoded. On Imperial CX3 point ``GBGRID_DATA_ROOT`` at persistent RDS
storage (see ``docs/hpc_setup.md``); the ``data/`` fallback is for tiny local
test runs only.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class Paths:
    root: Path
    raw: Path
    processed: Path
    release: Path
    logs: Path

    @classmethod
    def from_env(cls, root: str | os.PathLike | None = None,
                 env: Mapping[str, str] | None = None) -> "Paths":
        env = os.environ if env is None else env
        base = Path(root or env.get("GBGRID_DATA_ROOT") or "data")

        def pick(var: str, default: str) -> Path:
            value = env.get(var)
            return Path(value) if value else base / default

        return cls(root=base, raw=pick("GBGRID_RAW_DIR", "raw"),
                   processed=pick("GBGRID_PROCESSED_DIR", "processed"),
                   release=pick("GBGRID_RELEASE_DIR", "releases"),
                   logs=pick("GBGRID_LOG_DIR", "logs"))

    def as_dict(self) -> dict[str, str]:
        return {k: str(v) for k, v in self.__dict__.items()}
