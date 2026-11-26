"""Davlat papkalari kuzatuvchisi."""

import pytest
from fastapi.testclient import TestClient

AUTH = {"Authorization": "Bearer local-admin"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LINGVO_DB", str(tmp_path / "lingvo.db"))
    monkeypatch.setenv("INBOX_ROOT_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("INBOX_POLL_SEC", "3600")
    monkeypatch.setenv("INBOX_STABLE_SEC", "0")
    from app.services import folder_watcher
    folder_watcher._stable.clear()
    from app.main import app
    with TestClient(app) as test_client:
        yield test_client


def test_watcher_adds_txt_document(client, tmp_path):
    listed = client.get("/api/v1/admin/folders")
    assert listed.status_code == 200
    assert [item["country_code"] for item in listed.json()["items"]] == ["KZ", "KG", "TJ", "TM", "AF"]

    folder = tmp_path / "AF"
    folder.mkdir()
    (folder / "eslatma.txt").write_text("Yangi material", encoding="utf-8")
    patched = client.patch(
        "/api/v1/admin/folders/AF",
        headers=AUTH,
        json={"folder_path": str(folder), "auto_enabled": True},
    )
    assert patched.status_code == 200

    from app.services.folder_watcher import scan_country
    from app.db import document_count

    result = scan_country("AF")
    assert result["ingested"] == 1
    assert document_count() == 1
    saved = client.get("/api/v1/documents").json()["items"]
    fresh = next(item for item in saved if item.get("file") == "eslatma.txt")
    assert fresh["cc"] == "AF"
    assert len(fresh["file_hash"]) == 64


def test_same_file_is_skipped_by_hash(client, tmp_path):
    folder = tmp_path / "AF"
    folder.mkdir()
    body = "Bir xil mazmun"
    (folder / "eslatma.txt").write_text(body, encoding="utf-8")
    assert client.patch(
        "/api/v1/admin/folders/AF",
        headers=AUTH,
        json={"folder_path": str(folder)},
    ).status_code == 200

    from app.services.folder_watcher import scan_country
    from app.db import audit_count, document_count

    assert scan_country("AF")["ingested"] == 1
    (folder / "nusxa.txt").write_text(body, encoding="utf-8")
    again = scan_country("AF")
    assert again["ingested"] == 0
    assert again["skipped"] >= 1
    assert document_count() == 1
    assert audit_count("duplicate") >= 1


def test_patch_folder_path_and_auto(client, tmp_path):
    denied = client.patch("/api/v1/admin/folders/AF", json={"auto_enabled": False})
    assert denied.status_code == 403

    target = tmp_path / "af-yangi"
    updated = client.patch(
        "/api/v1/admin/folders/AF",
        headers=AUTH,
        json={"folder_path": str(target), "auto_enabled": False, "create_if_missing": True},
    )
    assert updated.status_code == 200
    item = next(row for row in updated.json()["items"] if row["country_code"] == "AF")
    assert item["folder_path"] == str(target)
    assert item["auto_enabled"] is False
    assert item["path_exists"] is True
    assert target.is_dir()
