"""Shu kompyuterning papkalarini tarmoqqa o‘qish uchun ochadi. Yozish yo‘q."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOTS = [Path("/mnt"), Path("/home"), Path("/srv"), Path("/opt"), Path("/data")]
PORT = 8766


def allowed(raw: str) -> Path:
    target = Path(raw or "/").expanduser()
    if not target.is_absolute():
        raise ValueError("Yo‘l mutlaq bo‘lsin")
    try:
        resolved = target.resolve()
    except OSError as exc:
        raise ValueError("Papka ochilmadi") from exc
    for root in ROOTS:
        try:
            root_resolved = root.resolve()
        except OSError:
            continue
        if resolved == root_resolved or root_resolved in resolved.parents:
            return resolved
    raise ValueError("Bu yo‘l ruxsat etilgan diskda emas")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, code: int, payload: dict | bytes, content_type: str = "application/json") -> None:
        body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/health":
            self._send(200, {"ok": True, "port": PORT})
            return
        raw = (query.get("path") or ["/"])[0]
        try:
            target = allowed(raw)
        except ValueError as exc:
            self._send(400, {"detail": str(exc)})
            return
        if parsed.path == "/browse":
            if not target.is_dir():
                self._send(404, {"detail": "Papka topilmadi"})
                return
            parent = None if target.parent == target else str(target.parent)
            dirs = []
            try:
                children = sorted(target.iterdir(), key=lambda item: item.name.lower())
            except PermissionError:
                self._send(403, {"detail": "Bu papkani ochishga ruxsat yo‘q"})
                return
            for child in children:
                if child.name.startswith("."):
                    continue
                try:
                    if child.is_dir():
                        dirs.append({"name": child.name, "path": str(child)})
                except OSError:
                    continue
                if len(dirs) >= 400:
                    break
            self._send(200, {"ok": True, "path": str(target), "parent": parent, "dirs": dirs})
            return
        if parsed.path == "/files":
            if not target.is_dir():
                self._send(404, {"detail": "Papka topilmadi"})
                return
            files = []
            for item in target.rglob("*"):
                parts = item.relative_to(target).parts
                if any(part.startswith(".") for part in parts):
                    continue
                try:
                    if not item.is_file():
                        continue
                    stat = item.stat()
                except OSError:
                    continue
                files.append({
                    "path": str(item),
                    "name": item.name,
                    "size": int(stat.st_size),
                    "mtime": float(stat.st_mtime),
                })
                if len(files) >= 5000:
                    break
            self._send(200, {"ok": True, "files": files})
            return
        if parsed.path == "/raw":
            if not target.is_file():
                self._send(404, {"detail": "Fayl topilmadi"})
                return
            self._send(200, target.read_bytes(), "application/octet-stream")
            return
        self._send(404, {"detail": "Topilmadi"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
