"""Remove metadata: the clean copy must not contain the name, and must keep the content."""
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import converters  # noqa: E402
from converters.tools import find, status  # noqa: E402

SECRET = "Secret Person"
TOOLS = status()


def clean(path, tmp_path):
    out_dir = tmp_path / f"out-{path.name}"
    out_dir.mkdir()
    out = converters.run("clean", [path], out_dir, {"_timeout": 120})[0]
    assert out.name.endswith(f" (clean){path.suffix}")
    assert SECRET.encode() not in out.read_bytes()
    return out


def test_pdf(tmp_path):
    import pymupdf as fitz
    src = tmp_path / "a.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "keep this text")
    doc.set_metadata({"author": SECRET, "creator": SECRET, "title": "t"})
    doc.save(src)
    out = clean(src, tmp_path)
    cleaned = fitz.open(out)
    assert not cleaned.metadata["author"] and "keep this text" in cleaned[0].get_text()


def test_docx(tmp_path):
    import docx
    src = tmp_path / "a.docx"
    d = docx.Document()
    d.add_paragraph("keep this text")
    d.core_properties.author = SECRET
    d.core_properties.last_modified_by = SECRET
    d.core_properties.comments = SECRET
    d.save(src)
    out = clean(src, tmp_path)
    cleaned = docx.Document(out)  # still opens
    assert cleaned.paragraphs[0].text == "keep this text"
    assert not cleaned.core_properties.author and not cleaned.core_properties.last_modified_by
    assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in zipfile.ZipFile(out).infolist())


def test_xlsx_and_pptx(tmp_path):
    import openpyxl
    from pptx import Presentation
    x = tmp_path / "a.xlsx"
    wb = openpyxl.Workbook()
    wb.active["A1"] = "keep"
    wb.properties.creator = SECRET
    wb.save(x)
    assert openpyxl.load_workbook(clean(x, tmp_path)).active["A1"].value == "keep"
    p = tmp_path / "b.pptx"
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[5]).shapes.title.text = "keep"
    prs.core_properties.author = SECRET
    prs.save(p)
    assert len(Presentation(clean(p, tmp_path)).slides) == 1


@pytest.mark.skipif(not TOOLS["exiftool"]["found"], reason="needs ExifTool")
def test_jpg_keeps_rotation(tmp_path):
    from PIL import Image
    src = tmp_path / "a.jpg"
    exif = Image.Exif()
    exif[0x013B] = SECRET  # Artist
    exif[0x0110] = "Secret Phone"  # camera model
    exif[0x0112] = 6  # rotated 90 degrees: must survive, or the photo shows sideways
    Image.new("RGB", (40, 20), "red").save(src, exif=exif)
    out = clean(src, tmp_path)
    tags = json.loads(subprocess.run([find("exiftool"), "-j", "-n", str(out)], capture_output=True, text=True).stdout)[0]
    assert "Artist" not in tags and "Model" not in tags and tags.get("Orientation") == 6


@pytest.mark.skipif(not TOOLS["ffmpeg"]["found"], reason="needs FFmpeg")
def test_mp3(tmp_path):
    src = tmp_path / "a.mp3"
    subprocess.run([find("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", "-metadata",
                    f"artist={SECRET}", "-metadata", "comment=gps here", str(src)], check=True)
    out = clean(src, tmp_path)
    assert b"gps here" not in out.read_bytes()


# --- metadata in less obvious places -------------------------------------------------------------------------------

def _photo(path):
    """A rotated JPEG with the author and GPS in its EXIF, and text appended after the picture (as phones do)."""
    from PIL import Image
    exif = Image.Exif()
    exif[0x013B] = SECRET
    exif[0x0112] = 6
    exif.get_ifd(0x8825)[2] = (51.0, 30.0, 0.0)  # GPS latitude
    Image.new("RGB", (40, 20), "red").save(path, exif=exif)
    path.write_bytes(path.read_bytes() + SECRET.encode())
    return path


def _check_photo(data):
    """No GPS, no author, but still rotated."""
    import io
    from PIL import Image
    exif = Image.open(io.BytesIO(data)).getexif()
    assert 0x8825 not in exif and 0x013B not in exif and exif.get(0x0112) == 6 and SECRET.encode() not in data


def _inject(path, parts, edits=()):
    """Adds or changes parts inside an Office zip, the way Word, Excel and PowerPoint write them."""
    with zipfile.ZipFile(path) as z:
        items = {n: z.read(n) for n in z.namelist()}
    for name, change in edits:
        items[name] = change(items[name])
    items.update(parts)
    with zipfile.ZipFile(path, "w") as z:
        for name, data in items.items():
            z.writestr(name, data)


def _unzipped(data):
    """Every part of an Office file, unpacked, including documents embedded in it."""
    import io
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return b"".join(_unzipped(z.read(n)) if n.endswith(".xlsx") else n.encode() + z.read(n) for n in z.namelist())


def test_pdf_hidden_places(tmp_path):
    import pymupdf as fitz
    src = tmp_path / "hidden.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(0, 0, 200, 100), filename=str(_photo(tmp_path / "p.jpg")))
    note = page.add_text_annot((300, 300), "keep this note")
    note.set_info(title=SECRET)
    note.update()
    doc.xref_set_key(page.xref, "PieceInfo", f"<</App<</Private({SECRET})>>>>")
    doc.xref_set_key(-1, "ID", "[<53454352455431> <53454352455431>]")
    doc.save(src)
    cleaned = fitz.open(clean(src, tmp_path))
    page = cleaned[0]
    assert "53454352455431" not in cleaned.pdf_trailer()
    assert cleaned.xref_get_key(page.xref, "PieceInfo")[0] == "null"
    assert [(a.info["content"], a.info["title"]) for a in page.annots()] == [("keep this note", "")]
    _check_photo(cleaned.extract_image(page.get_images()[0][0])["image"])
    assert page.get_pixmap().pixel(100, 50)[0] > 200  # the photo still draws


def test_word_hidden_places(tmp_path):
    import docx
    import openpyxl
    chart = tmp_path / "chart.xlsx"
    wb = openpyxl.Workbook()
    wb.properties.creator = SECRET
    wb.save(chart)
    src = tmp_path / "hidden.docx"
    d = docx.Document()
    d.add_paragraph("keep this text")
    d.add_picture(str(_photo(tmp_path / "p.jpg")))
    d.save(src)
    template = f'<Relationship Id="rIdT" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/attachedTemplate" Target="file:///C:/Users/{SECRET}/Normal.dotm" TargetMode="External"/>'
    _inject(src, {
        "word/embeddings/chart.xlsx": chart.read_bytes(),
        "customXml/item1.xml": f"<r>{SECRET}@example.com</r>".encode(),
        "word/printerSettings/printerSettings1.bin": f"\\\\{SECRET}\\printer".encode(),
        "word/_rels/settings.xml.rels": f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{template}</Relationships>'.encode(),
    }, [
        ("word/document.xml", lambda x: x.replace(b"</w:body>", f'<w:p w:rsidR="00C0FFEE"><w:ins w:id="9" w:author="{SECRET}" w:date="2020-01-01T00:00:00Z"><w:r><w:t>added</w:t></w:r></w:ins></w:p></w:body>'.encode())),
        ("word/settings.xml", lambda x: x.replace(b"</w:settings>", b'<w:attachedTemplate r:id="rIdT"/><w:rsids><w:rsidRoot w:val="00C0FFEE"/></w:rsids></w:settings>')),
    ])
    out = clean(src, tmp_path)
    parts = _unzipped(out.read_bytes())
    assert SECRET.encode() not in parts and b"C0FFEE" not in parts and b"2020-01-01" not in parts
    assert b"customXml/" not in parts and b"printerSettings" not in parts
    assert [p.text for p in docx.Document(out).paragraphs][0] == "keep this text"
    with zipfile.ZipFile(out) as z:
        _check_photo(z.read(next(n for n in z.namelist() if n.startswith("word/media/"))))


def test_excel_and_powerpoint_comment_authors(tmp_path):
    import openpyxl
    from openpyxl.comments import Comment
    from pptx import Presentation
    x = tmp_path / "hidden.xlsx"
    wb = openpyxl.Workbook()
    wb.active["A1"].comment = Comment("keep this comment", SECRET)
    wb.save(x)
    _inject(x, {}, [("xl/workbook.xml", lambda d: d.replace(b"<sheets>", f'<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><mc:Choice Requires="x15"><x15ac:absPath xmlns:x15ac="http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac" url="C:\\Users\\{SECRET}\\"/></mc:Choice></mc:AlternateContent><sheets>'.encode()))])
    out = clean(x, tmp_path)
    assert SECRET.encode() not in _unzipped(out.read_bytes())
    assert openpyxl.load_workbook(out).active["A1"].comment.text.endswith("keep this comment")
    p = tmp_path / "hidden.pptx"
    Presentation().save(p)
    _inject(p, {"ppt/commentAuthors.xml": f'<p:cmAuthorLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cmAuthor id="0" name="{SECRET}" initials="SP" lastIdx="1" clrIdx="0"/></p:cmAuthorLst>'.encode()})
    assert SECRET.encode() not in _unzipped(clean(p, tmp_path).read_bytes())


@pytest.mark.skipif(not TOOLS["exiftool"]["found"], reason="needs ExifTool")
def test_png_and_tiff_text(tmp_path):
    import struct
    import zlib
    from PIL import Image, PngImagePlugin
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", SECRET)
    info.add_itxt("Comment", SECRET)
    png = tmp_path / "a.png"
    Image.new("RGB", (8, 8), "red").save(png, pnginfo=info)
    private = b"prIv" + SECRET.encode()  # a chunk ExifTool doesn't know
    data = png.read_bytes()
    png.write_bytes(data[:33] + struct.pack(">I", len(private) - 4) + private
                    + struct.pack(">I", zlib.crc32(private)) + data[33:])
    assert Image.open(clean(png, tmp_path)).getpixel((0, 0)) == (255, 0, 0)
    tif = tmp_path / "a.tiff"
    page2 = Image.new("RGB", (8, 8), "blue")
    Image.new("RGB", (8, 8), "red").save(tif, save_all=True, append_images=[page2],
                                         tiffinfo={315: SECRET, 316: SECRET, 285: SECRET})  # artist, computer, page
    out = Image.open(clean(tif, tmp_path))
    out.seek(1)
    assert out.n_frames == 2 and out.getpixel((0, 0)) == (0, 0, 255)


def test_ico_png_text(tmp_path):
    import io
    import struct
    from PIL import Image, PngImagePlugin
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", SECRET)
    frame = io.BytesIO()
    Image.new("RGBA", (16, 16), "red").save(frame, "PNG", pnginfo=info)
    ico = tmp_path / "a.ico"
    ico.write_bytes(struct.pack("<HHHBBBBHHII", 0, 1, 1, 16, 16, 0, 0, 1, 32, len(frame.getvalue()), 22) + frame.getvalue())
    assert Image.open(clean(ico, tmp_path)).getpixel((0, 0)) == (255, 0, 0, 255)


@pytest.mark.skipif(not TOOLS["ffmpeg"]["found"], reason="needs FFmpeg")
def test_media_cover_chapters_attachments(tmp_path):
    from PIL import Image
    ff = find("ffmpeg")
    cover = tmp_path / "cover.jpg"
    Image.new("RGB", (16, 16)).save(cover, comment=SECRET.encode())
    chapters = tmp_path / "chapters.txt"
    chapters.write_text(f";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=500\ntitle={SECRET}\n")
    tone = ["-f", "lavfi", "-i", "sine=duration=1"]
    mp3, mov, mkv = tmp_path / "a.mp3", tmp_path / "a.mov", tmp_path / "a.mkv"
    subprocess.run([ff, "-v", "error", *tone, "-i", str(cover), "-map", "0", "-map", "1", "-c:v", "copy",
                    "-disposition:v", "attached_pic", str(mp3)], check=True)
    subprocess.run([ff, "-v", "error", *tone, "-i", str(chapters), "-map", "0", "-map_chapters", "1", str(mov)],
                   check=True)  # QuickTime keeps chapter titles in a text track
    font = tmp_path / "f.ttf"
    font.write_bytes(b"FONTDATA")
    subprocess.run([ff, "-v", "error", *tone, "-attach", str(font), "-attach", str(cover),
                    "-metadata:s:t:0", "mimetype=font/ttf", "-metadata:s:t:1", "mimetype=image/jpeg",
                    "-metadata:s:t:1", f"filename={SECRET}.jpg", str(mkv)], check=True)
    assert b"JFIF" not in clean(mp3, tmp_path).read_bytes()  # cover art gone
    clean(mov, tmp_path)
    assert b"FONTDATA" in clean(mkv, tmp_path).read_bytes()  # subtitle fonts stay, pictures go
