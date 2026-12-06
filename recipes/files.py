"""Files: read and write text, JSON and lines, list folders, and check paths.

Relative paths are resolved against `files.base_dir` from the run environment (default: the engine's working
folder). Set `files.root` to keep every step inside one folder: a path outside it fails the step.

    { "files": { "base_dir": "~/Documents/coco-data", "root": "~/Documents/coco-data" } }

Example:

    from coco import flow
    from recipes import files

    @flow
    def notes_index(folder: str = "notes") -> dict:
        found = files.list_dir(folder, "*.md")
        lines = []
        for f in found["files"]:
            text = files.read_text(f["path"])
            lines = lines + [f["name"] + ": " + str(len(text["text"])) + " characters"]
        files.write_text(folder + "/INDEX.txt", "\\n".join(lines))
        return {"count": found["count"]}
"""
import fnmatch
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from coco import step, log, env

ICON = "pi pi-folder-open"
COLOR = "#d97706"


class FilesError(Exception):
    """A file step could not do its job; the message says why."""


def _cfg() -> dict:
    cfg = env.get("files") or {}
    return dict(cfg.to_dict() if hasattr(cfg, "to_dict") else cfg)


def _path(path: str, what: str = "path") -> Path:
    text = str(path or "").strip()
    if not text:
        raise FilesError(f"{what} is empty")
    cfg = _cfg()
    p = Path(text).expanduser()
    if not p.is_absolute():
        base = cfg.get("base_dir")
        p = (Path(str(base)).expanduser() if base else Path.cwd()) / p
    p = p.resolve()
    root = cfg.get("root")
    if root:
        r = Path(str(root)).expanduser().resolve()
        if p != r and r not in p.parents:
            raise FilesError(f"{p} is outside the allowed folder {r} (files.root)")
    return p


def _stamp(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _entry(p: Path, base: Path) -> dict:
    st = p.stat()
    return {"name": p.name, "path": str(p), "relative": str(p.relative_to(base)) if base in p.parents else p.name,
            "is_dir": p.is_dir(), "size": 0 if p.is_dir() else st.st_size, "modified": _stamp(st.st_mtime),
            "extension": "" if p.is_dir() else p.suffix.lower()}


def _read(p: Path, encoding: str) -> str:
    if not p.exists():
        raise FilesError(f"{p} does not exist")
    if p.is_dir():
        raise FilesError(f"{p} is a folder, not a file")
    try:
        return p.read_text(encoding=encoding)
    except UnicodeDecodeError:
        raise FilesError(f"{p} is not {encoding} text (is it a binary file? try encoding \"latin-1\")") from None


def _write(p: Path, text: str, encoding: str, mode: str, overwrite: bool, make_dirs: bool) -> int:
    if p.is_dir():
        raise FilesError(f"{p} is a folder")
    if mode == "w" and p.exists() and not overwrite:
        raise FilesError(f"{p} already exists (set overwrite to true to replace it)")
    if not p.parent.exists():
        if not make_dirs:
            raise FilesError(f"the folder {p.parent} does not exist")
        p.parent.mkdir(parents=True, exist_ok=True)
    with p.open(mode, encoding=encoding, newline="") as fh:
        fh.write(text)
    return len(text.encode(encoding, "replace"))


# ---------------------------------------------------------------- reading
@step
def read_text(path: str, encoding: str = "utf-8") -> {"text": str, "path": str, "size": int}:
    """The whole text of a file."""
    p = _path(path)
    text = _read(p, encoding)
    log(f"read {p} ({len(text)} characters)")
    return {"text": text, "path": str(p), "size": p.stat().st_size}


@step
def read_lines(path: str, skip_empty: bool = False, encoding: str = "utf-8") -> {"lines": list, "count": int}:
    """A text file as a list of lines (without line endings); `skip_empty` drops blank lines."""
    p = _path(path)
    lines = _read(p, encoding).splitlines()
    if skip_empty:
        lines = [ln for ln in lines if ln.strip()]
    log(f"read {len(lines)} line(s) from {p}")
    return {"lines": lines, "count": len(lines)}


@step
def read_json(path: str, encoding: str = "utf-8") -> Any:
    """A JSON file, parsed: the dict, list or value it holds."""
    p = _path(path)
    try:
        data = json.loads(_read(p, encoding))
    except json.JSONDecodeError as e:
        raise FilesError(f"{p} is not valid JSON: {e.msg} at line {e.lineno}, column {e.colno}") from None
    log(f"read JSON from {p}")
    return data


# ---------------------------------------------------------------- writing
@step
def write_text(path: str, text: str, overwrite: bool = True, make_dirs: bool = True, encoding: str = "utf-8") -> {
        "path": str, "size": int}:
    """Write text to a file, replacing it (or failing when `overwrite` is false and it exists). Missing
    folders are created unless `make_dirs` is false."""
    p = _path(path)
    size = _write(p, "" if text is None else str(text), encoding, "w", overwrite, make_dirs)
    log(f"wrote {size} bytes to {p}")
    return {"path": str(p), "size": size}


@step
def append_text(path: str, text: str, newline: bool = True, encoding: str = "utf-8") -> {"path": str, "size": int}:
    """Add text to the end of a file (created if missing). With `newline`, a line break is added after it."""
    p = _path(path)
    chunk = ("" if text is None else str(text)) + ("\n" if newline else "")
    _write(p, chunk, encoding, "a", True, True)
    log(f"appended {len(chunk)} characters to {p}")
    return {"path": str(p), "size": p.stat().st_size}


@step
def write_lines(path: str, lines: list, overwrite: bool = True, encoding: str = "utf-8") -> {"path": str, "count": int}:
    """Write a list as lines (each item turned into text), ending with a line break."""
    p = _path(path)
    items = ["" if x is None else str(x) for x in (lines or [])]
    _write(p, "".join(f"{x}\n" for x in items), encoding, "w", overwrite, True)
    log(f"wrote {len(items)} line(s) to {p}")
    return {"path": str(p), "count": len(items)}


@step
def write_json(path: str, data: Any, indent: int = 2, overwrite: bool = True, encoding: str = "utf-8") -> {
        "path": str, "size": int}:
    """Write data as JSON (pretty-printed with `indent` spaces; 0 for one line)."""
    p = _path(path)
    try:
        text = json.dumps(data, indent=indent or None, ensure_ascii=False, default=str) + "\n"
    except (TypeError, ValueError) as e:
        raise FilesError(f"cannot write this as JSON: {e}") from None
    size = _write(p, text, encoding, "w", overwrite, True)
    log(f"wrote JSON to {p} ({size} bytes)")
    return {"path": str(p), "size": size}


# ---------------------------------------------------------------- folders
@step
def list_dir(path: str = ".", pattern: str = "*", recursive: bool = False, kind: str = "files",
             include_hidden: bool = False, sort: str = "name") -> {"files": list, "count": int, "folder": str}:
    """The entries of a folder, each with `name`, `path`, `relative`, `is_dir`, `size`, `modified` (UTC) and
    `extension`. `pattern` is a wildcard like `*.txt` or `report-*.csv` (several: `"*.md,*.txt"`);
    `recursive` looks in subfolders too; `kind` is `files`, `dirs` or `all`; `sort` is `name`, `modified`
    (newest first) or `size` (largest first)."""
    base = _path(path, "folder")
    if not base.exists():
        raise FilesError(f"{base} does not exist")
    if not base.is_dir():
        raise FilesError(f"{base} is a file, not a folder")
    if kind not in ("files", "dirs", "all"):
        raise FilesError("kind must be `files`, `dirs` or `all`")
    patterns = [x.strip() for x in str(pattern or "*").split(",") if x.strip()] or ["*"]
    found = []
    walker = base.rglob("*") if recursive else base.iterdir()
    for p in walker:
        rel_parts = p.relative_to(base).parts
        if not include_hidden and any(part.startswith(".") for part in rel_parts):
            continue
        if (kind == "files" and not p.is_file()) or (kind == "dirs" and not p.is_dir()):
            continue
        if not any(fnmatch.fnmatch(p.name, pat) for pat in patterns):
            continue
        try:
            found.append(_entry(p, base))
        except OSError:
            continue
    if sort == "modified":
        found.sort(key=lambda e: e["modified"], reverse=True)
    elif sort == "size":
        found.sort(key=lambda e: e["size"], reverse=True)
    else:
        found.sort(key=lambda e: e["relative"].lower())
    log(f"{len(found)} {'entr' + ('y' if len(found) == 1 else 'ies')} in {base}"
        + (f" matching {pattern}" if pattern not in ("", "*") else ""))
    return {"files": found, "count": len(found), "folder": str(base)}


@step
def make_dir(path: str) -> {"path": str, "created": bool}:
    """Create a folder (and its parents); fine if it already exists."""
    p = _path(path, "folder")
    if p.exists() and not p.is_dir():
        raise FilesError(f"{p} exists and is a file")
    created = not p.exists()
    p.mkdir(parents=True, exist_ok=True)
    log(f"{'created' if created else 'already there:'} {p}")
    return {"path": str(p), "created": created}


@step
def path_info(path: str) -> {"exists": bool, "is_file": bool, "is_dir": bool, "path": str, "name": str, "size": int,
                             "modified": str, "extension": str, "parent": str}:
    """Whether a path exists and what it is: use it to check before reading or writing."""
    p = _path(path)
    exists = p.exists()
    st = p.stat() if exists else None
    out = {"exists": exists, "is_file": p.is_file(), "is_dir": p.is_dir(), "path": str(p), "name": p.name,
           "size": st.st_size if st and p.is_file() else 0, "modified": _stamp(st.st_mtime) if st else "",
           "extension": p.suffix.lower(), "parent": str(p.parent)}
    log(f"{p}: {'folder' if out['is_dir'] else 'file' if out['is_file'] else 'does not exist'}")
    return out


@step
def join_path(folder: str, name: str) -> str:
    """A folder and a file name joined with the right separator (`join_path("out", name + ".txt")`)."""
    return str(Path(str(folder or "")) / str(name or ""))
