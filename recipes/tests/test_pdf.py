"""The pdf recipe on small PDFs made in the test."""
import shutil
from pathlib import Path

import pytest

import coco

pypdf = pytest.importorskip("pypdf")
pytest.importorskip("reportlab")
pytest.importorskip("pypdfium2")
from PIL import Image  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402


@pytest.fixture(scope="module")
def pdf():
    return coco.compile(coco.find_recipe("pdf").source, "recipes.pdf.coco", name="pdf").step_funcs


def make_pdf(path: Path, pages: int, label: str = "Page", image: bool = False) -> str:
    c = canvas.Canvas(str(path), pagesize=A4)
    for i in range(1, pages + 1):
        c.setFont("Helvetica", 24)
        c.drawString(72, 700, f"{label} {i}")
        if image:
            img = Image.effect_noise((1600, 1200), 80).convert("RGB")
            p = path.with_suffix(f".{i}.png")
            img.save(p)
            c.drawImage(str(p), 72, 200, 400, 300)
        c.showPage()
    c.save()
    return str(path)


def texts(path) -> list[str]:
    return [(p.extract_text() or "").strip() for p in pypdf.PdfReader(path).pages]


def test_merge_split_extract_remove_organize(pdf, tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 3, "A")
    b = make_pdf(tmp_path / "b.pdf", 2, "B")
    m = pdf["merge"]([a, b])
    assert m["pages"] == 5 and m["path"].endswith("a_merged.pdf")
    assert texts(m["path"]) == ["A 1", "A 2", "A 3", "B 1", "B 2"]

    s = pdf["split"](m["path"], ranges="1-2,3-")
    assert s["count"] == 2 and [len(texts(f)) for f in s["files"]] == [2, 3]
    each = pdf["split"](b)
    assert each["count"] == 2 and Path(each["files"][0]).name == "b_1.pdf"

    e = pdf["extract_pages"](m["path"], "5,1", output=str(tmp_path / "pick.pdf"))
    assert texts(e["path"]) == ["B 2", "A 1"]
    r = pdf["remove_pages"](m["path"], "2-4")
    assert texts(r["path"]) == ["A 1", "B 2"]
    o = pdf["organize"](m["path"], "last,1-2")
    assert texts(o["path"]) == ["B 2", "A 1", "A 2"]
    with pytest.raises(Exception, match="outside 1-5"):
        pdf["extract_pages"](m["path"], "4-9")
    with pytest.raises(Exception, match="every page"):
        pdf["remove_pages"](b, "1-")


def test_rotate(pdf, tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 3)
    r = pdf["rotate"](a, 90, pages="2")
    rot = [p.get("/Rotate", 0) for p in pypdf.PdfReader(r["path"]).pages]
    assert rot == [0, 90, 0]
    with pytest.raises(Exception, match="multiple of 90"):
        pdf["rotate"](a, 45)


def test_compress_makes_images_smaller(pdf, tmp_path):
    big = make_pdf(tmp_path / "photos.pdf", 2, image=True)
    c = pdf["compress"](big, image_quality=40, max_image_size=800)
    assert c["after"] < c["before"] and c["saved_percent"] > 10
    assert texts(c["path"]) == ["Page 1", "Page 2"]


def test_images_and_back(pdf, tmp_path):
    imgs = []
    for i, size in enumerate([(800, 600), (600, 900)]):
        p = tmp_path / f"img{i}.jpg"
        Image.new("RGB", size, (200, 50 * i, 30)).save(p)
        imgs.append(str(p))
    made = pdf["images_to_pdf"](imgs, page_size="a4", margin=36)
    pages = pypdf.PdfReader(made["path"]).pages
    assert made["pages"] == 2 and float(pages[0].mediabox.width) > float(pages[0].mediabox.height)  # landscape
    back = pdf["pdf_to_images"](made["path"], dpi=72, format="jpg")
    assert back["count"] == 2 and all(Path(f).exists() for f in back["files"])
    w, h = Image.open(back["files"][1]).size
    assert abs(w - 595) <= 1 and abs(h - 842) <= 1


def test_text_watermark_numbers(pdf, tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 3)
    t = pdf["extract_text"](a, pages="2-")
    assert t["pages"] == ["Page 2", "Page 3"]
    w = pdf["add_watermark"](a, "CONFIDENTIAL", pages="1")
    got = texts(w["path"])
    assert "CONFIDENTIAL" in got[0] and "CONFIDENTIAL" not in got[1]
    n = pdf["add_page_numbers"](a, template="Page {page} of {total}", skip_first=True, position="bottom-right")
    got = texts(n["path"])
    assert "of" not in got[0] and "Page 1 of 2" in got[1] and "Page 2 of 2" in got[2]
    with pytest.raises(Exception, match="position must be"):
        pdf["add_page_numbers"](a, position="middle")


def test_protect_unlock_info(pdf, tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 2)
    p = pdf["protect"](a, "s3cret")
    r = pypdf.PdfReader(p["path"])
    assert r.is_encrypted and not r.decrypt("wrong")
    assert pdf["info"](p["path"])["encrypted"] is True and pdf["info"](p["path"])["pages"] == 0
    with pytest.raises(Exception, match="password protected"):
        pdf["merge"]([p["path"]])
    with pytest.raises(Exception, match="wrong password"):
        pdf["unlock"](p["path"], "nope")
    u = pdf["unlock"](p["path"], "s3cret")
    assert not pypdf.PdfReader(u["path"]).is_encrypted and texts(u["path"]) == ["Page 1", "Page 2"]
    i = pdf["info"](a)
    assert i["pages"] == 2 and i["has_text"] and i["page_size"] == "595 x 842" and not i["encrypted"]


def test_missing_files_and_base_dir(pdf, tmp_path):
    with pytest.raises(Exception, match="file not found"):
        pdf["info"](str(tmp_path / "nope.pdf"))


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice is not installed")
def test_office_to_pdf(pdf, tmp_path):
    doc = tmp_path / "note.txt"
    doc.write_text("Hello from LibreOffice\n")
    r = pdf["office_to_pdf"](str(doc))
    assert r["pages"] == 1 and "Hello from LibreOffice" in texts(r["path"])[0]


@pytest.mark.skipif(not (shutil.which("ocrmypdf") and shutil.which("tesseract")), reason="ocrmypdf/Tesseract missing")
def test_ocr(pdf, tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 1, "Scanned")
    img = pdf["pdf_to_images"](a, dpi=200)["files"]
    scan = pdf["images_to_pdf"](img, output=str(tmp_path / "scan.pdf"))
    assert texts(scan["path"]) == [""]
    r = pdf["ocr"](scan["path"])
    assert "Scanned" in texts(r["path"])[0]


def test_in_a_flow_with_base_dir(tmp_path):
    make_pdf(tmp_path / "x.pdf", 4)
    src = '''
from coco import flow
from recipes import pdf

@flow
def shrink(file: str) -> dict:
    part = pdf.extract_pages(file, "1-2")
    numbered = pdf.add_page_numbers(part["path"])
    return numbered
'''
    res = coco.compile(src, name="shrink").run("shrink", {"file": "x.pdf"}, env={"pdf": {"base_dir": str(tmp_path)}})
    assert res.ok, res.error
    assert res.output["result"]["path"] == str(tmp_path / "x_extract_numbered.pdf")
    assert res.output["result"]["pages"] == 2


LOCK_FLOW = """
from coco import flow
from recipes import pdf

@flow
def lock(file: str) -> dict:
    locked = pdf.protect(file, "env:pdf_password")
    return locked
"""


def test_password_from_environment(tmp_path):
    make_pdf(tmp_path / "x.pdf", 1)
    res = coco.compile(LOCK_FLOW, name="lock").run("lock", {"file": str(tmp_path / "x.pdf")},
                                                   env={"pdf_password": "top-secret"})
    assert res.ok, res.error
    r = pypdf.PdfReader(res.output["result"]["path"])
    assert r.is_encrypted and r.decrypt("top-secret")
    assert "top-secret" not in str([e.payload for e in res.events])
