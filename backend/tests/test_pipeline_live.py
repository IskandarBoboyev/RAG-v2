"""Jonli konveyer: fayl turiga qarab bosqichlar va qayta urinish."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LINGVO_DB", str(tmp_path / "lingvo.db"))
    monkeypatch.setenv("INBOX_ROOT_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("INBOX_POLL_SEC", "3600")
    monkeypatch.setenv("INBOX_STABLE_SEC", "0")
    monkeypatch.setenv("PIPELINE_AUTORUN", "0")
    from app.services import folder_watcher
    folder_watcher._stable.clear()
    from app.main import app
    with TestClient(app) as test_client:
        yield test_client


def _ingest(folder, name: str) -> int:
    from app.services.pipeline import accept_file
    path = folder / name
    path.write_bytes(("pipeline-sinov-" + name).encode())
    result = accept_file(path, "AF", "ochiq", source="upload")
    assert result["status"] == "ingested"
    return result["id"]


def _job(client: TestClient, doc_id: int) -> dict:
    jobs = client.get("/api/v1/pipeline/live").json()["jobs"]
    return next(job for job in jobs if job["doc_id"] == doc_id)


def test_live_stages_match_file_type(client, tmp_path):
    audio = _ingest(tmp_path, "gap.mp3")
    video = _ingest(tmp_path, "lavha.mp4")
    image = _ingest(tmp_path, "skan-hujjat.pdf")
    photo = _ingest(tmp_path, "rasm.jpg")
    docx = _ingest(tmp_path, "hisobot.docx")
    pdf = _ingest(tmp_path, "matn.pdf")

    assert [s["label"] for s in _job(client, audio)["stages"]] == [
        "Qabul (SHA-256)",
        "Denoise + VAD",
        "STT",
        "Diarizatsiya",
        "Tarjima + Xulosa",
        "Critic tekshiruvi",
        "Qdrant indeks",
    ]
    assert [s["target_server"] for s in _job(client, audio)["stages"]][1:4] == ["S3 :8021", "S3 :8022", "ixtiyoriy :8026"]
    assert _job(client, audio)["file_type"] == "audio"
    assert _job(client, audio)["stages"][0]["status"] == "done"
    assert "SHA-256" in _job(client, audio)["stages"][0]["detail"]

    video_job = _job(client, video)
    assert video_job["file_type"] == "video"
    assert [s["label"] for s in video_job["stages"]][1] == "FFmpeg audio"
    assert len(video_job["stages"]) == 8

    assert _job(client, image)["file_type"] == "image"
    assert _job(client, photo)["file_type"] == "image"
    assert [s["label"] for s in _job(client, image)["stages"]][1] == "OCR matn + jadval"
    assert _job(client, image)["stages"][1]["target_server"] == "ixtiyoriy"

    for doc_id in (docx, pdf):
        job = _job(client, doc_id)
        assert job["file_type"] == "document"
        assert [s["label"] for s in job["stages"]] == [
            "Qabul (SHA-256)",
            "Matn/jadval ajratish",
            "Tarjima + Xulosa",
            "Critic tekshiruvi",
            "Qdrant indeks",
        ]
        assert job["source"] == "upload"
        assert job["country_code"] == "AF"

    live = client.get("/api/v1/pipeline/live").json()
    assert live["watcher_active"] is True
    assert "active_count" in live and "queued_count" in live
    assert live["failed_count"] == 0


def test_retry_restarts_failed_stage(client, tmp_path):
    doc_id = _ingest(tmp_path, "ovoz.wav")
    from app import db
    with db._lock:
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE pipeline_stages SET status = 'failed', error = 'S3 javob bermadi' WHERE doc_id = ? AND stage_id = 'denoise'",
                (doc_id,),
            )
            conn.execute("UPDATE pipeline_jobs SET status = 'failed', error = 'S3 javob bermadi' WHERE doc_id = ?", (doc_id,))
            conn.commit()
        finally:
            conn.close()

    blocked = client.post(f"/api/v1/pipeline/{doc_id}/retry")
    assert blocked.status_code == 200
    body = blocked.json()
    denoise = next(stage for stage in body["stages"] if stage["id"] == "denoise")
    accept = next(stage for stage in body["stages"] if stage["id"] == "accept")
    assert accept["status"] == "done"
    assert denoise["status"] == "pending"
    assert denoise["error"] == ""
    assert body["status"] == "queued"

    missing = client.post("/api/v1/pipeline/999999/retry")
    assert missing.status_code == 404

    done = client.post(f"/api/v1/pipeline/{doc_id}/retry")
    assert done.status_code == 409
