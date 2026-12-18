from datetime import UTC, datetime, timedelta

import pytest

from leon.storage.db import Store
from tests._core_fakes import make_report


@pytest.fixture
def store():
    s = Store(":memory:")
    yield s
    s.close()


def test_save_get_roundtrip(store):
    r = make_report("abc")
    store.save(r)
    got = store.get("abc")
    assert got == r
    assert store.get("missing") is None


def test_list_most_recent_first(store):
    now = datetime.now(UTC)
    store.save(make_report("old", created_at=now - timedelta(days=2)))
    store.save(make_report("new", created_at=now))
    items = store.list()
    assert [i["id"] for i in items] == ["new", "old"]
    assert items[0]["full_name"] == "Jeanne Dupont"
    assert items[0]["purpose_basis"] == "due_diligence"
    assert items[0]["findings_count"] == 2
    assert set(items[0]) == {
        "id",
        "full_name",
        "created_at",
        "expires_at",
        "purpose_basis",
        "findings_count",
    }


def test_delete(store):
    store.save(make_report("x"))
    assert store.delete("x") is True
    assert store.get("x") is None
    assert store.delete("x") is False


def test_purge_expired(store):
    now = datetime.now(UTC)
    store.save(make_report("expired", created_at=now - timedelta(days=40), days=30))
    store.save(make_report("alive", created_at=now))
    assert store.get("expired") is None  # déjà invisible
    assert store.purge_expired() == 1
    assert [i["id"] for i in store.list()] == ["alive"]
    assert store.purge_expired() == 0


def test_audit_never_stores_findings(store):
    r = make_report("a1")
    store.audit_report("search", r)
    store.audit("purge", purpose_note="1 rapport")
    entries = store.list_audit()
    assert [e["action"] for e in entries] == ["purge", "search"]
    e = entries[1]
    assert e["report_id"] == "a1" and e["full_name"] == "Jeanne Dupont"
    assert e["purpose_basis"] == "due_diligence"
    assert e["purpose_note"] == r.purpose.note
    assert "Mandat ACME" not in str(entries)
    assert store.list_audit(limit=1)[0]["action"] == "purge"
    with pytest.raises(ValueError):
        store.audit("hack")


def test_file_database_persists(tmp_path):
    path = str(tmp_path / "sub" / "leon.db")
    s1 = Store(path)
    s1.save(make_report("p"))
    s1.close()
    s2 = Store(path)
    assert s2.get("p") is not None
    s2.close()
