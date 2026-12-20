"""RelateStore: the GraphStore port over the existing Relate store in realcount/graph.py.

graph.py stays the Relate storage boundary and is not changed. This adapter only opens the
store read-only through graph.py's connection helper and runs the port's read queries.
relate and graph.py are imported lazily, so realcount.graphstore imports on a machine
without relate-db.
"""

from __future__ import annotations

from importlib import metadata
from pathlib import Path
from typing import Any

from .clusters import cluster_summaries
from .protocol import ClusterSummary, GraphSnapshot, GraphStoreError, StoreLifecycle
from .snapshot import file_sha256, read_snapshot


def _graph_module():
    try:
        from .. import graph
    except ImportError as exc:
        raise ImportError(
            "RelateStore needs relate-db. Install the project dependencies with "
            "pip install -e ."
        ) from exc
    return graph


def relate_version() -> str:
    try:
        return metadata.version("relate-db")
    except metadata.PackageNotFoundError:
        return "unknown"


class RelateStore(StoreLifecycle):
    """Read-only view of a Relate .rl store."""

    engine = "Relate"

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._graph = _graph_module()
        if not self.path.is_file():
            raise GraphStoreError(f"Relate store not found: {self.path.name}")
        # Keep the context manager alive; dropping it would close the connection.
        self._connection = self._graph._connect(self.path, read_only=True)
        self._db = self._connection.__enter__()

    def _release(self) -> None:
        self._connection.__exit__(None, None, None)

    def read(self, cypher: str, /, **params: Any) -> list[dict[str, Any]]:
        self._check_open()
        return [dict(row) for row in self._db.execute(cypher, params)]

    def snapshot(self) -> GraphSnapshot:
        self._check_open()
        origin = f"data/{self.path.name}@sha256:{file_sha256(self.path)}"
        return read_snapshot(self.read, engine=self.engine, engine_version=relate_version(),
                             origin=origin)

    def clusters(self) -> tuple[ClusterSummary, ...]:
        self._check_open()
        return cluster_summaries(self.read)
