"""Lingvo serveri diski, shu kompyuter agenti va SSH orqali papka."""

from __future__ import annotations

import base64
import json
import shlex
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

AGENT_PORT = 8766


def kind_of(spec: str) -> tuple[str, str, str]:
    text = (spec or "").strip()
    if text.startswith("net://"):
        host, path = _split_host(text[6:])
        return "net", host, path
    if text.startswith("ssh://"):
        host, path = _split_host(text[6:])
        return "ssh", host, path
    return "local", "", text


def _split_host(rest: str) -> tuple[str, str]:
    host, sep, path = rest.partition("/")
    if not sep:
        return host, "/"
    return host, "/" + path


def is_remote(spec: str) -> bool:
    return kind_of(spec)[0] != "local"


def qualify(host: str, path: str) -> str:
    clean = path if path.startswith("/") else "/" + path
    if not host or host == "local":
        return clean
    if host.startswith("net:"):
        return "net://" + host[4:] + clean
    if host.startswith("ssh:"):
        return "ssh://" + host[4:] + clean
    return clean


def _agent_base(host: str) -> str:
    if ":" in host:
        return "http://" + host
    return "http://" + host + ":" + str(AGENT_PORT)


def _agent_urls(host: str, suffix: str) -> list[str]:
    primary = _agent_base(host) + suffix
    urls = [primary]
    bare = host.split(":")[0]
    tunnel = "http://127.0.0.1:" + str(AGENT_PORT) + suffix
    if bare == "192.168.1.60" and tunnel not in urls:
        urls.insert(0, tunnel)
    return urls


def _http_json(url: str, timeout: int = 12) -> dict:
    request = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        try:
            detail = json.loads(detail).get("detail") or detail
        except json.JSONDecodeError:
            pass
        raise RuntimeError(str(detail)[:240]) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("Kompyuter ochilmadi: " + str(exc.reason)[:180]) from exc


def _agent_json(host: str, suffix: str, timeout: int = 12) -> dict:
    last = None
    for url in _agent_urls(host, suffix):
        try:
            return _http_json(url, timeout)
        except RuntimeError as exc:
            last = exc
    raise last or RuntimeError("Kompyuter ochilmadi")


def _ssh_json(host: str, mode: str, path: str) -> dict:
    script = r"""
import base64, json, os, sys
root = base64.b64decode(sys.argv[1]).decode()
mode = sys.argv[2]
if mode == "dirs":
    if not os.path.isdir(root):
        print(json.dumps({"detail": "Papka topilmadi"}))
        raise SystemExit(0)
    parent = None if os.path.dirname(root) == root else os.path.dirname(root)
    dirs = []
    try:
        names = sorted(os.listdir(root), key=str.lower)
    except PermissionError:
        print(json.dumps({"detail": "Bu papkani ochishga ruxsat yo‘q"}))
        raise SystemExit(0)
    for name in names:
        if name.startswith("."):
            continue
        full = os.path.join(root, name)
        if os.path.isdir(full):
            dirs.append({"name": name, "path": full})
        if len(dirs) >= 400:
            break
    print(json.dumps({"ok": True, "path": root, "parent": parent, "dirs": dirs}))
elif mode == "files":
    found = []
    if os.path.isdir(root):
        for base, folders, files in os.walk(root):
            folders[:] = [item for item in folders if not item.startswith(".")]
            for name in files:
                if name.startswith("."):
                    continue
                full = os.path.join(base, name)
                try:
                    stat = os.stat(full)
                except OSError:
                    continue
                found.append({"path": full, "name": name, "size": int(stat.st_size), "mtime": float(stat.st_mtime)})
                if len(found) >= 5000:
                    break
    print(json.dumps({"ok": True, "files": found}))
elif mode == "raw":
    if not os.path.isfile(root):
        print("")
        raise SystemExit(2)
    print(base64.b64encode(open(root, "rb").read()).decode())
"""
    payload = base64.b64encode(path.encode()).decode()
    command = "python3 -c " + shlex.quote(script) + " " + shlex.quote(payload) + " " + shlex.quote(mode)
    try:
        done = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=8", host, command],
            capture_output=True,
            timeout=40,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("SSH ulanmadi: " + str(exc)[:180]) from exc
    if done.returncode != 0 and mode != "raw":
        err = (done.stderr or b"").decode(errors="replace").strip()
        raise RuntimeError(err[:240] or "SSH ulanmadi")
    text = (done.stdout or b"").decode(errors="replace").strip()
    if mode == "raw":
        if done.returncode != 0 or not text:
            raise RuntimeError("Fayl o‘qilmadi")
        return {"raw": text}
    try:
        data = json.loads(text.splitlines()[-1])
    except json.JSONDecodeError as exc:
        raise RuntimeError("Masofaviy javob o‘qilmadi") from exc
    if data.get("detail"):
        raise RuntimeError(str(data["detail"]))
    return data


def browse(host: str, path: str) -> dict:
    spec_host = (host or "").strip()
    raw = (path or "/").strip() or "/"
    if not spec_host or spec_host == "local":
        return _browse_local(raw)
    if spec_host.startswith("ssh:"):
        data = _ssh_json(spec_host[4:], "dirs", raw if raw.startswith("/") else "/" + raw)
        return {"ok": True, "path": data["path"], "parent": data.get("parent"), "dirs": data.get("dirs") or [], "host": spec_host}
    host_name = spec_host[4:] if spec_host.startswith("net:") else spec_host
    target = raw if raw.startswith("/") else "/" + raw
    data = _agent_json(host_name, "/browse?path=" + urllib.parse.quote(target))
    return {"ok": True, "path": data.get("path") or target, "parent": data.get("parent"), "dirs": data.get("dirs") or [], "host": "net:" + host_name}


def _browse_local(raw: str) -> dict:
    if raw and not Path(raw).expanduser().is_absolute():
        target = (Path(__file__).resolve().parents[2] / raw).expanduser()
    else:
        target = Path(raw).expanduser() if raw else Path("/")
    try:
        target = target.resolve()
    except OSError as exc:
        raise RuntimeError("Papka ochilmadi") from exc
    if not target.is_dir():
        target = target.parent
    if not target.is_dir():
        raise RuntimeError("Papka topilmadi")
    parent = None if target.parent == target else str(target.parent)
    try:
        children = sorted(target.iterdir(), key=lambda item: item.name.lower())
    except PermissionError as exc:
        raise RuntimeError("Bu papkani ochishga ruxsat yo‘q") from exc
    dirs = []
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
    return {"ok": True, "path": str(target), "parent": parent, "dirs": dirs, "host": "local"}


def exists_dir(spec: str) -> bool:
    mode, host, path = kind_of(spec)
    if mode == "local":
        return Path(path).expanduser().is_dir()
    try:
        if mode == "net":
            data = _agent_json(host, "/browse?path=" + urllib.parse.quote(path), timeout=6)
            return bool(data.get("ok"))
        _ssh_json(host, "dirs", path)
        return True
    except RuntimeError:
        return False


def list_files(spec: str) -> list[dict]:
    mode, host, path = kind_of(spec)
    if mode == "local":
        root = Path(path)
        found = []
        if not root.is_dir():
            return found
        for item in root.rglob("*"):
            parts = item.relative_to(root).parts
            if any(part.startswith(".") for part in parts) or not item.is_file():
                continue
            try:
                stat = item.stat()
            except OSError:
                continue
            found.append({"path": str(item), "name": item.name, "size": int(stat.st_size), "mtime": float(stat.st_mtime)})
        return found
    if mode == "net":
        data = _agent_json(host, "/files?path=" + urllib.parse.quote(path), timeout=30)
        return data.get("files") or []
    data = _ssh_json(host, "files", path)
    return data.get("files") or []


def fetch(spec: str, file_path: str) -> Path:
    mode, host, _root = kind_of(spec)
    name = Path(file_path).name
    cache = Path(__file__).resolve().parents[2] / "var" / "remote-cache" / host.replace("/", "_")
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / name
    if mode == "net":
        last = None
        for url in _agent_urls(host, "/raw?path=" + urllib.parse.quote(file_path)):
            try:
                with urllib.request.urlopen(url, timeout=60) as response:
                    dest.write_bytes(response.read())
                return dest
            except urllib.error.URLError as exc:
                last = exc
        raise RuntimeError("Fayl o‘qilmadi: " + str(getattr(last, "reason", last))[:160])
    data = _ssh_json(host, "raw", file_path)
    dest.write_bytes(base64.b64decode(data["raw"]))
    return dest
