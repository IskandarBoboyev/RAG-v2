"""Ovozli yordamchi: bo'sh audio va ulanmagan nutq xizmati matn o'ylab topmaydi."""

import struct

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


def _wav() -> bytes:
    data = b"\x00\x00" * 1600
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16, b"data", len(data),
    )
    return header + data


def test_voice_turn_rejects_empty_audio(client):
    response = client.post("/api/v1/voice/turn", files=[("file", ("gap.wav", b"", "audio/wav"))])
    assert response.status_code == 400


def test_voice_turn_does_not_invent_transcript(client):
    response = client.post(
        "/api/v1/voice/turn",
        files=[("file", ("gap.wav", _wav(), "audio/wav")), ("scope", (None, "all"))],
    )
    assert response.status_code == 200
    body = response.json()
    assert "segments" not in body
    denoise = body["stages"]["denoise"]
    stt = body["stages"]["stt"]
    if not denoise["online"]:
        assert body["query"] == ""
        assert body["reason"] == "denoise_offline"
        assert "paragraphs" not in body
    elif not stt["online"]:
        assert body["query"] == ""
        assert body["reason"] in {"stt_empty", "stt_offline"}
        assert "paragraphs" not in body
    else:
        assert body["query"].strip()
        assert body["paragraphs"]
