"""Pure change detection: compare the S3 listing with the persisted inventory."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class RemoteObject:
    key: str
    etag: str
    last_modified: datetime
    size: int


@dataclass(frozen=True)
class KnownObject:
    etag: str
    is_deleted: bool


@dataclass
class ChangeSet:
    created: list[RemoteObject] = field(default_factory=list)
    updated: list[RemoteObject] = field(default_factory=list)
    unchanged: list[RemoteObject] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)


def diff_inventory(
    remote: Iterable[RemoteObject], known: Mapping[str, KnownObject]
) -> ChangeSet:
    """Classify every object. `remote` must be a COMPLETE listing."""
    changes = ChangeSet()
    seen: set[str] = set()
    for obj in remote:
        seen.add(obj.key)
        previous = known.get(obj.key)
        if previous is None or previous.is_deleted:
            changes.created.append(obj)
        elif previous.etag != obj.etag:
            changes.updated.append(obj)
        else:
            changes.unchanged.append(obj)
    changes.deleted = sorted(
        key for key, item in known.items() if key not in seen and not item.is_deleted
    )
    return changes
