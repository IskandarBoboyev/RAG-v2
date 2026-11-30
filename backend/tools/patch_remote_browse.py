from pathlib import Path

main = Path("/home/admin1/lingvo/backend/app/main.py")
text = main.read_text()
start = text.find("def admin_browse_folders(")
end = text.find("@app.patch", start)
if start < 0 or end < 0:
    raise SystemExit("browse markers missing")
text = text[:start] + """def admin_browse_folders(path: str = \"\", host: str = \"\", _user: str = Depends(require_local)):
    from app.services.remote_fs import browse
    try:
        return browse(host, path)
    except RuntimeError as exc:
        message = str(exc)
        code = 404 if \"topilmadi\" in message else 400
        raise HTTPException(code, message) from exc


""" + text[end:]
old_patch = """        target = Path(path).expanduser()
        if body.create_if_missing:
            target.mkdir(parents=True, exist_ok=True)
        if not target.is_dir():
            raise HTTPException(400, \"Bu yoʻl papka emas: \" + path)
        path = str(target.resolve())
"""
new_patch = """        from app.services.remote_fs import exists_dir, is_remote
        if is_remote(path):
            if not exists_dir(path):
                raise HTTPException(400, \"Bu yoʻl papka emas: \" + path)
        else:
            target = Path(path).expanduser()
            if body.create_if_missing:
                try:
                    target.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    raise HTTPException(400, \"Papka yaratilmadi: \" + str(exc)) from exc
            if not target.is_dir():
                raise HTTPException(400, \"Bu yoʻl papka emas: \" + path)
            path = str(target.resolve())
"""
if old_patch not in text:
    raise SystemExit("patch block missing")
main.write_text(text.replace(old_patch, new_patch, 1))
print("main patched")

db = Path("/home/admin1/lingvo/backend/app/db.py")
d = db.read_text()
needle = "def _supported_count(path: str) -> int:\n"
if needle not in d or "def _path_exists" in d:
    raise SystemExit("db marker unexpected")
insert = '''def _path_exists(path: str) -> bool:
    from app.services.remote_fs import exists_dir
    return exists_dir(path)


'''
d = d.replace(needle, insert + needle, 1)
old_body = '''    from app.config import WATCH_EXTENSIONS
    root = Path(path)
    if not root.is_dir():
        return 0
'''
new_body = '''    from app.config import WATCH_EXTENSIONS
    from app.services.remote_fs import is_remote, list_files
    if is_remote(path):
        try:
            return sum(1 for item in list_files(path) if Path(item["name"]).suffix.lower() in WATCH_EXTENSIONS)
        except Exception:
            return 0
    root = Path(path)
    if not root.is_dir():
        return 0
'''
if old_body not in d:
    raise SystemExit("count body missing")
d = d.replace(old_body, new_body, 1)
d = d.replace('"path_exists": Path(path).is_dir(),', '"path_exists": _path_exists(path),', 1)
db.write_text(d)
print("db patched")
