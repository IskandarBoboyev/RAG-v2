"""Ommaviy yuklash: davlat, ichki papka va dublikat."""

import time

import pytest
from fastapi.testclient import TestClient


def _wait(client: TestClient, batch_id: str) -> dict:
    last = {}
    for _ in range(50):
        last = client.get(f"/api/v1/ingest/batches/{batch_id}").json()
        if last.get("status") == "done":
            return last
        time.sleep(0.05)
    raise AssertionError(last)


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


def _docs(client: TestClient) -> list[dict]:
    return client.get("/api/v1/documents").json()["items"]


def _upload(client: TestClient, items: list[tuple[str, bytes, str]], **fields: str):
    files = []
    for name, payload, relative in items:
        files.append(("files", (name, payload, "application/octet-stream")))
        files.append(("relative_paths", (None, relative)))
    for key, value in fields.items():
        files.append((key, (None, value)))
    return client.post("/api/v1/ingest/upload-batch", files=files)


def test_upload_batch_binds_files_to_afghanistan(client):
    response = _upload(
        client,
        [
            ("hisobot.docx", b"not-a-real-docx", "hisobot.docx"),
            ("arxiv.pdf", b"%PDF-1.4\n", "arxiv.pdf"),
            ("eslatma.txt", "Yangi arxiv".encode(), "eslatma.txt"),
        ],
        country_code="AF",
        classification="xizmat_uchun",
        topic="arxiv",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["queued_count"] == 3
    done = _wait(client, body["batch_id"])
    assert done["done"] == 3
    saved = {item["file"]: item["cc"] for item in _docs(client)}
    assert saved["hisobot.docx"] == "AF"
    assert saved["arxiv.pdf"] == "AF"
    assert saved["eslatma.txt"] == "AF"


def test_auto_country_from_subfolder(client):
    response = _upload(
        client,
        [
            ("doc1.txt", b"qozog", "KZ/doc1.txt"),
            ("doc2.txt", b"tojik", "TJ/doc2.txt"),
        ],
        country_code="AUTO_FROM_SUBFOLDER",
        classification="ochiq",
    )
    assert response.status_code == 200
    _wait(client, response.json()["batch_id"])
    saved = {item["file"]: item["cc"] for item in _docs(client)}
    assert saved["doc1.txt"] == "KZ"
    assert saved["doc2.txt"] == "TJ"


def test_duplicate_upload_is_skipped(client):
    first = _upload(
        client,
        [("eslatma.txt", b"bir xil", "eslatma.txt")],
        country_code="AF",
        classification="maxfiy",
    )
    assert first.status_code == 200
    _wait(client, first.json()["batch_id"])
    second = _upload(
        client,
        [("eslatma.txt", b"bir xil", "eslatma.txt")],
        country_code="AF",
        classification="maxfiy",
    )
    assert second.status_code == 200
    body = second.json()
    assert body["skipped_count"] >= 1
    assert body["queued_count"] == 0
    assert sum(1 for item in _docs(client) if item["file"] == "eslatma.txt") == 1
