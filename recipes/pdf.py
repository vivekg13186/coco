"""PDF: the everyday PDF tools, run on this machine (nothing is uploaded anywhere).

Organize: merge, split, extract_pages, remove_pages, organize, rotate.
Optimize: compress, ocr.
Convert: images_to_pdf, pdf_to_images, office_to_pdf, extract_text.
Edit: add_watermark, add_page_numbers.
Security: protect, unlock.
Inspect: info.

Files are paths on the machine that runs `coco-server` (`~` works; relative paths are relative to
`env.pdf.base_dir` when set, else to the folder the engine was started in). When you leave `output` empty,
the result is written next to the input with a suffix (`report.pdf` -> `report_compressed.pdf`); existing
files with that name are replaced.

Page lists are 1-based, like a print dialog: `"1-3,5,9-"` means pages 1 to 3, 5, and 9 to the end;
`"-2"` means the first two pages; `"last"` the last page. Empty means all pages.

Needs: pypdf, pypdfium2, Pillow and reportlab (installed with Coco). OCR needs `ocrmypdf` and Tesseract,
Office conversion needs LibreOffice (see each step).

Optional settings in the run environment, under `pdf`: `{"base_dir": "~/Documents/pdf"}`.
"""
import io
import os
import shutil
import subprocess
from pathlib import Path

from coco import step, log, env

ICON = "pi pi-file-pdf"
COLOR = "#e5322d"


class PdfError(Exception):
    """A PDF step could not do its job; the message says why."""


# ---------------------------------------------------------------- helpers
def _base_dir() -> Path:
    cfg = env.get("pdf") or {}
    base = cfg.get("base_dir") if hasattr(cfg, "get") else None
    return Path(base).expanduser() if base else Path.cwd()


def _path(p: str, must_exist: bool = True) -> Path:
    if not p or not str(p).strip():
        raise PdfError("a file path is empty")
    path = Path(str(p).strip()).expanduser()
    if not path.is_absolute():
        path = _base_dir() / path
    if must_exist and not path.exists():
        raise PdfError(f"file not found: {path}")
    return path


def _out(source: Path, output: str, suffix: str, ext: str = ".pdf") -> Path:
    if output:
        out = _path(output, must_exist=False)
    else:
        out = source.with_name(f"{source.stem}_{suffix}{ext}")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def _out_dir(source: Path, output_dir: str, suffix: str) -> Path:
    d = _path(output_dir, must_exist=False) if output_dir else source.with_name(f"{source.stem}_{suffix}")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _pypdf():
    try:
        import pypdf
        return pypdf
    except ImportError:
        raise PdfError("the pdf recipe needs pypdf: pip install pypdf") from None


def _reader(path: Path, password: str = ""):
    pypdf = _pypdf()
    try:
        r = pypdf.PdfReader(str(path))
    except Exception as e:
        raise PdfError(f"{path.name} is not a readable PDF: {e}") from None
    if r.is_encrypted:
        if not r.decrypt(password or ""):
            raise PdfError(f"{path.name} is password protected: use unlock with its password first")
    return r


def parse_pages(spec: str, total: int) -> list[int]:
    """`"1-3,5,9-"` -> 0-based page indexes, in the order given. Empty means all pages."""
    spec = (spec or "").replace(" ", "").lower()
    if not spec or spec == "all":
        return list(range(total))
    out: list[int] = []
    for part in spec.split(","):
        if not part:
            continue
        part = part.replace("last", str(total))
        if "-" in part:
            a, _, b = part.partition("-")
            start = int(a) if a else 1
            end = int(b) if b else total
        else:
            start = end = int(part) if part.isdigit() else -1
        if start < 1 or end > total or start > end:
            raise PdfError(f"page range `{part}` is outside 1-{total}")
        out.extend(range(start - 1, end))
    return out


def _secret(value: str) -> str:
    """`env:name` reads a value from the run environment, so it never appears in run history."""
    if value and value.startswith("env:"):
        key = value[4:]
        v = env.get(key)
        if v is None:
            raise PdfError(f"the run environment has no `{key}`")
        return str(v)
    return value


def _write(writer, out: Path) -> None:
    with open(out, "wb") as fh:
        writer.write(fh)


def _result(out: Path, pages: int) -> dict:
    return {"path": str(out), "pages": pages, "size": out.stat().st_size}


def _copy_pages(reader, indexes: list[int]):
    w = _pypdf().PdfWriter()
    for i in indexes:
        w.add_page(reader.pages[i])
    return w


# ---------------------------------------------------------------- organize
@step
def merge(files: list[str], output: str = "") -> {"path": str, "pages": int, "size": int}:
    """Combine PDFs into one, in the order given. `output` defaults to `<first>_merged.pdf`."""
    if len(files) < 1:
        raise PdfError("merge needs at least one file")
    paths = [_path(f) for f in files]
    w = _pypdf().PdfWriter()
    for p in paths:
        w.append(_reader(p))
    out = _out(paths[0], output, "merged")
    _write(w, out)
    log("merged", len(paths), "files into", out.name, "·", len(w.pages), "pages")
    return _result(out, len(w.pages))


@step
def split(file: str, ranges: str = "", output_dir: str = "") -> {"files": list[str], "count": int}:
    """Split a PDF into several files. `ranges` like `"1-3,4-6,7-"` makes one file per range;
    empty makes one file per page. Files go to `output_dir` (default `<name>_split/`)."""
    src = _path(file)
    r = _reader(src)
    total = len(r.pages)
    groups: list[list[int]] = []
    if ranges.strip():
        for part in ranges.split(","):
            if part.strip():
                groups.append(parse_pages(part, total))
    else:
        groups = [[i] for i in range(total)]
    d = _out_dir(src, output_dir, "split")
    width = len(str(total))
    files = []
    for g in groups:
        label = f"{g[0] + 1:0{width}d}" if len(g) == 1 else f"{g[0] + 1:0{width}d}-{g[-1] + 1:0{width}d}"
        out = d / f"{src.stem}_{label}.pdf"
        _write(_copy_pages(r, g), out)
        files.append(str(out))
    log("split", src.name, "into", len(files), "files in", str(d))
    return {"files": files, "count": len(files)}


@step
def extract_pages(file: str, pages: str, output: str = "") -> {"path": str, "pages": int, "size": int}:
    """Keep only the given pages (e.g. `"1-3,7"`), in that order, in a new PDF."""
    src = _path(file)
    r = _reader(src)
    idx = parse_pages(pages, len(r.pages))
    out = _out(src, output, "extract")
    _write(_copy_pages(r, idx), out)
    log("extracted", len(idx), "pages from", src.name)
    return _result(out, len(idx))


@step
def remove_pages(file: str, pages: str, output: str = "") -> {"path": str, "pages": int, "size": int}:
    """Delete the given pages (e.g. `"2,5-6"`) and keep the rest."""
    src = _path(file)
    r = _reader(src)
    drop = set(parse_pages(pages, len(r.pages)))
    keep = [i for i in range(len(r.pages)) if i not in drop]
    if not keep:
        raise PdfError("that would remove every page")
    out = _out(src, output, "trimmed")
    _write(_copy_pages(r, keep), out)
    log("removed", len(drop), "pages from", src.name)
    return _result(out, len(keep))


@step
def organize(file: str, order: str, output: str = "") -> {"path": str, "pages": int, "size": int}:
    """Rearrange pages: `order` lists the pages in their new order, e.g. `"3,1,2,4-"`. Pages left out are
    dropped; a page listed twice appears twice."""
    src = _path(file)
    r = _reader(src)
    idx = parse_pages(order, len(r.pages))
    out = _out(src, output, "organized")
    _write(_copy_pages(r, idx), out)
    log("reordered", src.name, "·", len(idx), "pages")
    return _result(out, len(idx))


@step
def rotate(file: str, degrees: int = 90, pages: str = "", output: str = "") -> {"path": str, "pages": int,
                                                                                 "size": int}:
    """Rotate pages clockwise by 90, 180 or 270 degrees (negative turns counter-clockwise). Empty `pages`
    rotates every page."""
    if degrees % 90:
        raise PdfError("degrees must be a multiple of 90")
    src = _path(file)
    r = _reader(src)
    which = set(parse_pages(pages, len(r.pages)))
    w = _pypdf().PdfWriter()
    for i, page in enumerate(r.pages):
        added = w.add_page(page)
        if i in which:
            added.rotate(degrees)
    out = _out(src, output, "rotated")
    _write(w, out)
    log("rotated", len(which), "pages of", src.name, "by", degrees, "degrees")
    return _result(out, len(r.pages))


# ---------------------------------------------------------------- optimize
def _drop_duplicates(writer) -> None:
    """Remove duplicate and unused objects (the keyword names changed in pypdf 7)."""
    for kwargs in ({"remove_duplicates": True, "remove_unreferenced": True},
                   {"remove_identicals": True, "remove_orphans": True}):
        try:
            writer.compress_identical_objects(**kwargs)
            return
        except Exception as e:  # TypeError or pypdf's DeprecationError for the other version's names
            if not isinstance(e, TypeError) and "deprecated" not in str(e):
                raise


@step
def compress(file: str, output: str = "", image_quality: int = 70, max_image_size: int = 2000) -> {
        "path": str, "before": int, "after": int, "saved_percent": float}:
    """Make a PDF smaller: recompress images as JPEG at `image_quality` (1-95), shrink images larger than
    `max_image_size` pixels on their longest side, compress page content and drop duplicate objects.
    Text stays sharp. If the result would not be smaller, the original is copied unchanged."""
    from PIL import Image
    src = _path(file)
    pypdf = _pypdf()
    w = pypdf.PdfWriter(clone_from=_reader(src))
    images = 0
    for page in w.pages:
        for img in page.images:
            try:
                pil = img.image
                if pil is None:
                    continue
                if max(pil.size) > max_image_size > 0:
                    pil.thumbnail((max_image_size, max_image_size), Image.LANCZOS)
                if pil.mode in ("RGBA", "LA", "P"):
                    pil = pil.convert("RGB")
                img.replace(pil, quality=max(1, min(95, image_quality)))
                images += 1
            except Exception as e:  # unusual image encodings: keep them as they are
                log("kept an image as is:", str(e), level="debug")
        page.compress_content_streams()
    _drop_duplicates(w)
    out = _out(src, output, "compressed")
    buf = io.BytesIO()
    w.write(buf)
    before = src.stat().st_size
    if buf.tell() < before:
        out.write_bytes(buf.getvalue())
    else:
        shutil.copyfile(src, out)
        log("already compact: kept the original", level="warning")
    after = out.stat().st_size
    saved = round(100 * (before - after) / before, 1) if before else 0.0
    log("compressed", src.name, f"{before:,} -> {after:,} bytes", f"({saved}% smaller)", "·", images, "images")
    return {"path": str(out), "before": before, "after": after, "saved_percent": saved}


@step
def ocr(file: str, output: str = "", language: str = "eng", force: bool = False) -> {"path": str, "pages": int,
                                                                                      "size": int}:
    """Make a scanned PDF searchable: adds an invisible text layer with OCR. `language` is a Tesseract
    language code (`eng`, `nld`, `deu`, or several: `eng+nld`). Pages that already have text are skipped
    unless `force` is True.

    Needs `ocrmypdf` (pip install ocrmypdf) and Tesseract (macOS: brew install tesseract tesseract-lang)."""
    src = _path(file)
    out = _out(src, output, "ocr")
    exe = shutil.which("ocrmypdf")
    if exe is None:
        raise PdfError("OCR needs ocrmypdf and Tesseract: pip install ocrmypdf, and on macOS "
                       "brew install tesseract tesseract-lang")
    cmd = [exe, "--language", language, "--output-type", "pdf", "--force-ocr" if force else "--skip-text",
           str(src), str(out)]
    log("running", " ".join(cmd[:-2]), src.name)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if p.returncode not in (0, 6):  # 6: the file already had text, nothing to do
        raise PdfError(f"ocrmypdf failed ({p.returncode}): {p.stderr.strip()[-600:]}")
    if p.returncode == 6:
        shutil.copyfile(src, out)
        log("the PDF already has text; use force=True to OCR it anyway", level="warning")
    return _result(out, len(_reader(out).pages))


# ---------------------------------------------------------------- convert
PAGE_SIZES = {"a4": (595.28, 841.89), "letter": (612.0, 792.0), "a3": (841.89, 1190.55)}


@step
def images_to_pdf(images: list[str], output: str = "", page_size: str = "fit", margin: int = 0) -> {
        "path": str, "pages": int, "size": int}:
    """One page per image (JPG, PNG, ...). `page_size` is `fit` (the page takes the image's size), `a4`,
    `letter` or `a3` (the image is centred, upright or landscape to match). `margin` is in points
    (72 = 1 inch)."""
    from PIL import Image, ImageOps
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader
    if not images:
        raise PdfError("images_to_pdf needs at least one image")
    paths = [_path(i) for i in images]
    out = _out(paths[0], output, "images")
    c = canvas.Canvas(str(out))
    for p in paths:
        img = ImageOps.exif_transpose(Image.open(p))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        iw, ih = img.size
        dpi = img.info.get("dpi", (72, 72))[0] or 72
        w_pt, h_pt = iw * 72 / dpi, ih * 72 / dpi
        if page_size.lower() == "fit":
            pw, ph = w_pt + 2 * margin, h_pt + 2 * margin
        else:
            size = PAGE_SIZES.get(page_size.lower())
            if not size:
                raise PdfError(f"page_size must be fit, {', '.join(PAGE_SIZES)}")
            pw, ph = size if ih >= iw else (size[1], size[0])
        scale = min((pw - 2 * margin) / w_pt, (ph - 2 * margin) / h_pt, 1.0 if page_size == "fit" else 10.0)
        dw, dh = w_pt * scale, h_pt * scale
        c.setPageSize((pw, ph))
        c.drawImage(ImageReader(img), (pw - dw) / 2, (ph - dh) / 2, dw, dh)
        c.showPage()
    c.save()
    log("made", out.name, "from", len(paths), "images")
    return _result(out, len(paths))


@step
def pdf_to_images(file: str, output_dir: str = "", dpi: int = 150, format: str = "png", pages: str = "") -> {
        "files": list[str], "count": int}:
    """Save pages as images: `format` png or jpg, at `dpi` (150 for screens, 300 for print). Files go to
    `output_dir` (default `<name>_images/`), named `<name>_<page>.<format>`."""
    import pypdfium2 as pdfium
    fmt = format.lower().replace("jpeg", "jpg")
    if fmt not in ("png", "jpg"):
        raise PdfError("format must be png or jpg")
    src = _path(file)
    _reader(src)  # clear error for unreadable or protected files
    doc = pdfium.PdfDocument(str(src))
    try:
        idx = parse_pages(pages, len(doc))
        d = _out_dir(src, output_dir, "images")
        width = len(str(len(doc)))
        files = []
        for i in idx:
            pil = doc[i].render(scale=dpi / 72).to_pil()
            out = d / f"{src.stem}_{i + 1:0{width}d}.{fmt}"
            if fmt == "jpg":
                pil.convert("RGB").save(out, quality=90)
            else:
                pil.save(out)
            files.append(str(out))
    finally:
        doc.close()
    log("saved", len(files), fmt.upper(), "images to", str(d))
    return {"files": files, "count": len(files)}


def _soffice() -> str | None:
    for name in ("soffice", "libreoffice"):
        if shutil.which(name):
            return shutil.which(name)
    mac = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    return mac if os.path.exists(mac) else None


@step
def office_to_pdf(file: str, output_dir: str = "") -> {"path": str, "pages": int, "size": int}:
    """Convert a Word, Excel, PowerPoint or OpenDocument file (doc, docx, xls, xlsx, ppt, pptx, odt, ...)
    to PDF with LibreOffice. The PDF goes to `output_dir` (default: next to the file).

    Needs LibreOffice (macOS: brew install --cask libreoffice)."""
    src = _path(file)
    exe = _soffice()
    if exe is None:
        raise PdfError("office_to_pdf needs LibreOffice: on macOS brew install --cask libreoffice")
    d = _path(output_dir, must_exist=False) if output_dir else src.parent
    d.mkdir(parents=True, exist_ok=True)
    profile = Path(os.environ.get("TMPDIR", "/tmp")) / "coco-soffice-profile"
    cmd = [exe, f"-env:UserInstallation=file://{profile}", "--headless", "--convert-to", "pdf", "--outdir",
           str(d), str(src)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    out = d / f"{src.stem}.pdf"
    if p.returncode != 0 or not out.exists():
        raise PdfError(f"LibreOffice could not convert {src.name}: {(p.stderr or p.stdout).strip()[-600:]}")
    log("converted", src.name, "to", out.name)
    return _result(out, len(_reader(out).pages))


@step
def extract_text(file: str, pages: str = "", password: str = "") -> {"text": str, "pages": list[str]}:
    """The text of a PDF: `text` is everything, `pages` the text of each page. Scanned PDFs have no
    text: run `ocr` first."""
    src = _path(file)
    r = _reader(src, _secret(password))
    idx = parse_pages(pages, len(r.pages))
    texts = [(r.pages[i].extract_text() or "").strip() for i in idx]
    if not any(texts):
        log("no text found: the PDF may be scanned images (try ocr)", level="warning")
    return {"text": "\n\n".join(texts), "pages": texts}


# ---------------------------------------------------------------- edit
def _overlay(width: float, height: float, draw) -> object:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height))
    draw(c, width, height)
    c.save()
    buf.seek(0)
    return _pypdf().PdfReader(buf).pages[0]


def _stamp(src: Path, output: str, suffix: str, which: set[int], draw) -> dict:
    r = _reader(src)
    w = _pypdf().PdfWriter()
    for i, page in enumerate(r.pages):
        added = w.add_page(page)
        if i in which:
            box = added.mediabox
            rot = (added.get("/Rotate") or 0) % 360
            width, height = float(box.width), float(box.height)
            ov = _overlay(height if rot in (90, 270) else width, width if rot in (90, 270) else height,
                          lambda c, pw, ph, _i=i: draw(c, pw, ph, _i))
            if rot:
                added.transfer_rotation_to_content()
            added.merge_page(ov)
    out = _out(src, output, suffix)
    _write(w, out)
    return _result(out, len(r.pages))


@step
def add_watermark(file: str, text: str, output: str = "", opacity: float = 0.15, font_size: int = 60,
                  angle: int = 45, color: str = "#888888", pages: str = "") -> {"path": str, "pages": int,
                                                                                 "size": int}:
    """Stamp `text` (e.g. CONFIDENTIAL or DRAFT) across the middle of each page, at `angle` degrees,
    see-through (`opacity` 0-1)."""
    from reportlab.lib.colors import HexColor
    src = _path(file)
    which = set(parse_pages(pages, len(_reader(src).pages)))

    def draw(c, pw, ph, _i):
        c.saveState()
        c.setFillColor(HexColor(color))
        c.setFillAlpha(max(0.0, min(1.0, opacity)))
        c.setFont("Helvetica-Bold", font_size)
        c.translate(pw / 2, ph / 2)
        c.rotate(angle)
        c.drawCentredString(0, -font_size / 3, text)
        c.restoreState()

    res = _stamp(src, output, "watermarked", which, draw)
    log("watermarked", len(which), "pages of", src.name, "with", repr(text))
    return res


POSITIONS = ("bottom-center", "bottom-right", "bottom-left", "top-center", "top-right", "top-left")


@step
def add_page_numbers(file: str, output: str = "", position: str = "bottom-center", start: int = 1,
                     template: str = "{page} / {total}", font_size: int = 10, skip_first: bool = False,
                     margin: int = 28) -> {"path": str, "pages": int, "size": int}:
    """Number the pages. `template` can use `{page}` and `{total}` (e.g. `"Page {page} of {total}"`).
    `position` is one of bottom-center, bottom-right, bottom-left, top-center, top-right, top-left.
    `skip_first` leaves a cover page unnumbered (numbering then starts on page 2 with `start`)."""
    if position not in POSITIONS:
        raise PdfError(f"position must be one of {', '.join(POSITIONS)}")
    src = _path(file)
    total_pages = len(_reader(src).pages)
    first = 1 if skip_first else 0
    which = set(range(first, total_pages))
    total = total_pages - first + start - 1

    def draw(c, pw, ph, i):
        label = template.format(page=i - first + start, total=total)
        c.setFont("Helvetica", font_size)
        y = margin if position.startswith("bottom") else ph - margin - font_size
        if position.endswith("center"):
            c.drawCentredString(pw / 2, y, label)
        elif position.endswith("right"):
            c.drawRightString(pw - margin, y, label)
        else:
            c.drawString(margin, y, label)

    res = _stamp(src, output, "numbered", which, draw)
    log("numbered", len(which), "pages of", src.name)
    return res


# ---------------------------------------------------------------- security
@step
def protect(file: str, password: str, output: str = "", owner_password: str = "", allow_printing: bool = True,
            allow_copying: bool = False) -> {"path": str, "pages": int, "size": int}:
    """Encrypt a PDF (AES-256) so it opens only with `password`. `owner_password` (default: a random one)
    unlocks full editing rights; `allow_printing` and `allow_copying` set what people with `password` may do.

    Tip: pass `"env:pdf_password"` to read the password from the run environment, so it never appears in
    run history (passwords given directly are stored with the run's inputs)."""
    password, owner_password = _secret(password), _secret(owner_password)
    if not password:
        raise PdfError("the password is empty")
    pypdf = _pypdf()
    src = _path(file)
    w = pypdf.PdfWriter(clone_from=_reader(src))
    from pypdf.constants import UserAccessPermissions as P
    perms = P(0)
    if allow_printing:
        perms |= P.PRINT | P.PRINT_TO_REPRESENTATION
    if allow_copying:
        perms |= P.EXTRACT | P.EXTRACT_TEXT_AND_GRAPHICS
    owner = owner_password or os.urandom(16).hex()
    w.encrypt(user_password=password, owner_password=owner, algorithm="AES-256", permissions_flag=perms)
    out = _out(src, output, "protected")
    _write(w, out)
    log("protected", src.name, "with AES-256")
    return _result(out, len(w.pages))


@step
def unlock(file: str, password: str, output: str = "") -> {"path": str, "pages": int, "size": int}:
    """Remove the password from a PDF you have the password for (`"env:name"` reads it from the run
    environment)."""
    password = _secret(password)
    pypdf = _pypdf()
    src = _path(file)
    r = pypdf.PdfReader(str(src))
    if not r.is_encrypted:
        log("not password protected: copied as is", level="warning")
    elif not r.decrypt(password):
        raise PdfError(f"wrong password for {src.name}")
    w = pypdf.PdfWriter(clone_from=r)
    out = _out(src, output, "unlocked")
    _write(w, out)
    log("unlocked", src.name)
    return _result(out, len(w.pages))


# ---------------------------------------------------------------- inspect
@step
def info(file: str, password: str = "") -> {"pages": int, "size": int, "encrypted": bool, "title": str,
                                              "author": str, "has_text": bool, "page_size": str}:
    """Facts about a PDF: page count, file size, whether it is encrypted, title and author, whether its
    first pages have text (scanned PDFs don't), and the first page's size in points."""
    pypdf = _pypdf()
    src = _path(file)
    r = pypdf.PdfReader(str(src))
    encrypted = r.is_encrypted
    if encrypted and not r.decrypt(_secret(password) or ""):
        return {"pages": 0, "size": src.stat().st_size, "encrypted": True, "title": "", "author": "",
                "has_text": False, "page_size": ""}
    meta = r.metadata or {}
    has_text = any((p.extract_text() or "").strip() for p in r.pages[:3])
    box = r.pages[0].mediabox if r.pages else None
    return {"pages": len(r.pages), "size": src.stat().st_size, "encrypted": encrypted,
            "title": str(meta.get("/Title") or ""), "author": str(meta.get("/Author") or ""),
            "has_text": has_text, "page_size": f"{float(box.width):.0f} x {float(box.height):.0f}" if box else ""}
