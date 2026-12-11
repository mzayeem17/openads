from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from openads_core.cache import ReportCache
from openads_core.guard import WriteGuard
from openads_core.runtime import Runtime
from openads_core.tools import all_tools

from openads_buyside.product import PRODUCT


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def rt(tmp_path: Path) -> Runtime:
    guard = WriteGuard(enabled=False, secret=b"k" * 32, audit_path=tmp_path / "audit.jsonl")
    return Runtime(connectors=[], guard=guard, cache=ReportCache())


@pytest.fixture
def tool(rt: Runtime) -> Callable[[str], Callable[..., dict[str, Any]]]:
    specs = {s.name: s.fn for s in all_tools(PRODUCT, rt)}
    return lambda name: specs[name]
