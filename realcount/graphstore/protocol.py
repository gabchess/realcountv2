"""The graph store port: one read and snapshot contract that Relate and Neo4j both satisfy.

RealCount's follower graph has no follower-to-follower follows. X exports only link each
follower to the owner (FOLLOWS, plus the reverse FOLLOWS for mutuals). Account-to-account
links are LOOKS_LIKE edges that rings.py writes between followers sharing features from at
least two families: avatar (HAS_AVATAR), creation week (CREATED_IN), follow wave
(ARRIVED_IN), handle shape (HANDLE_SHAPE) and bio template (BIO_TEMPLATE). Every adapter
keeps that model as stored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

SYNTHETIC_PREFIX = "synthetic-"

# Shared feature families, as (relationship, label, key property), mirroring rings.FAMILIES.
FEATURE_FAMILIES: tuple[tuple[str, str, str], ...] = (
    ("HAS_AVATAR", "Avatar", "hash"),
    ("CREATED_IN", "Cohort", "week"),
    ("ARRIVED_IN", "FollowWave", "window"),
    ("HANDLE_SHAPE", "Pattern", "regex_id"),
    ("BIO_TEMPLATE", "Template", "id"),
)

ACCOUNT_FIELDS = ("id", "tier", "engaged", "mutual", "verified", "protected", "activity_status")


class GraphStoreError(RuntimeError):
    """A graph store refused an operation or holds data the port cannot export."""


@dataclass(frozen=True)
class Account:
    id: str
    tier: str | None = None
    engaged: bool = False
    mutual: bool = False
    verified: bool = False
    protected: bool = False
    activity_status: str | None = None
    ring: str | None = None
    protected_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class Feature:
    """A shared feature node. key is the family's key property value."""

    family: str
    key: str


@dataclass(frozen=True)
class Ring:
    id: str
    size: int
    pair_count: int


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    kind: str
    family_count: int | None = None


@dataclass(frozen=True)
class GraphSnapshot:
    """Engine-neutral copy of one RealCount graph, safe to move between stores."""

    engine: str
    engine_version: str
    origin: str
    owner_id: str | None
    accounts: tuple[Account, ...]
    features: tuple[Feature, ...] = ()
    rings: tuple[Ring, ...] = ()
    posts: tuple[str, ...] = ()
    feature_edges: tuple[Edge, ...] = ()
    looks_like: tuple[Edge, ...] = ()
    memberships: tuple[Edge, ...] = ()
    follows: tuple[Edge, ...] = ()
    engaged: tuple[Edge, ...] = ()
    meta: dict[str, Any] = field(default_factory=dict)

    def require_synthetic(self) -> None:
        """Refuse to move or export a graph whose account ids are not synthetic."""
        bad = [a.id for a in self.accounts if not a.id.startswith(SYNTHETIC_PREFIX)]
        if bad or (self.owner_id is not None and not self.owner_id.startswith(SYNTHETIC_PREFIX)):
            raise GraphStoreError(
                f"Only synthetic stores can be copied or exported; {len(bad)} account ids "
                "do not start with 'synthetic-'."
            )


@dataclass(frozen=True)
class ClusterSummary:
    """One of the four display clusters: engaged core, dormant, look-alike rings, protected."""

    id: str
    label: str
    members: int


@runtime_checkable
class GraphStore(Protocol):
    """Read-side port over a RealCount graph database."""

    engine: str

    def read(self, cypher: str, /, **params: Any) -> list[dict[str, Any]]:
        """Run one read query with named parameters and return plain rows."""
        ...

    def snapshot(self) -> GraphSnapshot:
        """Copy the stored graph into an engine-neutral snapshot."""
        ...

    def clusters(self) -> tuple[ClusterSummary, ...]:
        """Count the four display clusters."""
        ...

    def close(self) -> None:
        """Release the connection."""
        ...

    def __enter__(self) -> "GraphStore": ...

    def __exit__(self, *exc: object) -> None: ...


class StoreLifecycle:
    """Context manager and idempotent close shared by the adapters."""

    _closed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _release(self) -> None:  # pragma: no cover - adapters override
        raise NotImplementedError

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._release()

    def _check_open(self) -> None:
        if self._closed:
            raise GraphStoreError(f"{type(self).__name__} is closed.")
