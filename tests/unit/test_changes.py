from datetime import datetime, timezone

from app.services.changes import KnownObject, RemoteObject, diff_inventory

NOW = datetime.now(timezone.utc)


def remote(key: str, etag: str) -> RemoteObject:
    return RemoteObject(key=key, etag=etag, last_modified=NOW, size=1)


def test_classifies_created_updated_unchanged_deleted():
    known = {
        "same": KnownObject("1", False),
        "edited": KnownObject("1", False),
        "gone": KnownObject("1", False),
    }
    result = diff_inventory([remote("same", "1"), remote("edited", "2"), remote("new", "1")], known)
    assert [o.key for o in result.created] == ["new"]
    assert [o.key for o in result.updated] == ["edited"]
    assert [o.key for o in result.unchanged] == ["same"]
    assert result.deleted == ["gone"]


def test_deleted_objects_are_reported_once_and_can_be_recreated():
    known = {"a": KnownObject("1", True)}
    assert diff_inventory([], known).deleted == []
    assert [o.key for o in diff_inventory([remote("a", "1")], known).created] == ["a"]
