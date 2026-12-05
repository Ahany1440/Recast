"""Remove metadata: makes a clean copy, '<name> (clean).<ext>', with the same content.

PDF: PyMuPDF. Word/Excel/PowerPoint: rewrite the document properties inside the zip.
Images: ExifTool. Audio/video: FFmpeg (streams copied as they are, so no quality loss).
Pictures inside PDFs and Office files, PNG text and TIFF text tags are cleaned byte by byte, so pixels never change.
"""
import io
import re
import struct
import subprocess
import zipfile
from pathlib import Path

from .tools import ConversionError, require, run

OFFICE = {"docx", "xlsx", "pptx"}
EMPTY_CORE = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
              '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
              'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
              'xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"/>')
# Comment and tracked-change authors ("w:author", "w:initials", "author", "userName") inside the document parts.
AUTHOR_ATTR = re.compile(rb'\b((?:\w+:)?(?:author|initials|userId|providerId|userName))="[^"]*"')
APP_TAGS = re.compile(rb"<(Company|Manager|Template|HyperlinkBase|TotalTime)>[^<]*</\1>")
# Word's edit dates and revision-session and document ids, which tie copies to the PC and session they came from,
# and the path of the template (C:\Users\<name>\...).
WORD_IDS = re.compile(rb'\s(?:w:rsid\w*|w:date|w16du:dateUtc|w16cex:dateUtc)="[^"]*"|<w:rsids>.*?</w:rsids>'
                      rb'|<w1[45]:docId\b[^>]*/>|<w:attachedTemplate\b[^>]*/>', re.S)
EXCEL_PATH = re.compile(rb'(<x15ac:absPath\b[^>]*\burl=")[^"]*')  # the folder the workbook was last saved in
PEOPLE_PARTS = re.compile(r"(persons/person\d*|commentAuthors|/authors)\.xml$")  # the lists of comment authors
EMBEDDED = (".docx", ".xlsx", ".pptx", ".docm", ".xlsm", ".pptm")  # e.g. the spreadsheet behind every chart

KEEP_APP = {0xE0: b"JFIF\0", 0xE2: b"ICC_PROFILE\0", 0xEE: b"Adobe"}  # JPEG segments that affect how it looks
# PNG chunks that draw the picture (colour, transparency, animation); text, time stamps and private chunks go.
PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"cHRM", b"gAMA", b"iCCP", b"sBIT", b"sRGB", b"cICP",
            b"mDCV", b"cLLI", b"pHYs", b"bKGD", b"acTL", b"fcTL", b"fdAT", b"eXIf"}
TIFF_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
TIFF_META = {700, 33723, 34377, 37510}  # XMP, IPTC, Photoshop, user comment


def _out(src, out_dir):
    src = Path(src)
    return Path(out_dir) / f"{src.stem} (clean){src.suffix.lower()}"


def _jpeg(data):
    """A JPEG without its metadata segments or anything appended after the picture (phones hide second images and
    videos there). The compressed picture is copied byte for byte; colour profile and rotation stay."""
    if data[:2] != b"\xff\xd8":
        return data
    out, i = [data[:2]], 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker, size = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
        if marker == 0xFF:  # fill byte before a marker
            i += 1
            continue
        if marker == 0xDA:  # start of the picture: copy it through the end-of-image marker
            j = i + 2 + size
            while j < len(data) - 1:
                if data[j] == 0xFF and data[j + 1] not in (0, 0xFF) and not 0xD0 <= data[j + 1] <= 0xD7:
                    if data[j + 1] == 0xD9:
                        j += 2
                        break
                    j += 2 + int.from_bytes(data[j + 2:j + 4], "big")  # tables between progressive scans
                else:
                    j += 1
            out.append(data[i:j])
            from PIL import Image
            try:
                turn = Image.open(io.BytesIO(data)).getexif().get(0x0112)
            except Exception:
                turn = None
            if turn in range(2, 9):
                exif = Image.Exif()
                exif[0x0112] = turn
                exif = exif.tobytes()
                out.insert(2 if out[1][:2] == b"\xff\xe0" else 1,
                           b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif)
            return b"".join(out)
        seg = data[i:i + 2 + size]
        sig = KEEP_APP.get(marker)
        if not (0xE0 <= marker <= 0xEF or marker == 0xFE) or (sig and seg[4:].startswith(sig)):
            out.append(seg)
        i += 2 + size
    raise ConversionError("A picture in this file is damaged, so its metadata couldn't be removed.")


def _png(data, keep=PNG_KEEP):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return data
    out, i = [data[:8]], 8
    while i + 8 <= len(data):
        end = i + 12 + int.from_bytes(data[i:i + 4], "big")
        if data[i + 4:i + 8] in keep:
            out.append(data[i:end])
        i = end
    return b"".join(out)


def _ico(data):
    """An icon with its PNG-compressed sizes cleaned (the BMP-compressed ones can't hold metadata)."""
    count = int.from_bytes(data[4:6], "little")
    head = bytearray(data[:6 + 16 * count])
    images, offset = [], len(head)
    for k in range(count):
        size, at = struct.unpack_from("<II", data, 6 + 16 * k + 8)
        images.append(_png(data[at:at + size], PNG_KEEP - {b"eXIf"}))
        struct.pack_into("<II", head, 6 + 16 * k + 8, len(images[-1]), offset)
        offset += len(images[-1])
    return bytes(head) + b"".join(images)


def _tiff(path):
    """Blank the text tags (artist, camera, computer name, page names...) and XMP/IPTC on every page of a TIFF, and
    everything in leftover EXIF/GPS blocks. ExifTool only clears some of them, on the first page."""
    data = bytearray(Path(path).read_bytes())
    e = "<" if data[:2] == b"II" else ">"
    if data[:2] not in (b"II", b"MM") or struct.unpack_from(e + "H", data, 2)[0] != 42:
        return  # shortcut: BigTIFF isn't walked, only ExifTool's cleaning applies; rare outside scientific imaging
    todo, seen = [(struct.unpack_from(e + "I", data, 4)[0], False)], set()
    while todo:
        ifd, wipe_all = todo.pop()
        if ifd in seen or not 8 <= ifd <= len(data) - 2:
            continue
        seen.add(ifd)
        n = struct.unpack_from(e + "H", data, ifd)[0]
        for at in range(ifd + 2, min(ifd + 2 + 12 * n, len(data) - 11), 12):
            tag, typ, count = struct.unpack_from(e + "HHI", data, at)
            size = count * TIFF_SIZES.get(typ, 0)
            where = at + 8 if size <= 4 else struct.unpack_from(e + "I", data, at + 8)[0]
            if where + size > len(data):
                continue
            if tag in (330, 34665, 34853) and typ in (4, 13):  # previews, EXIF block, GPS block
                todo += [(o, tag != 330) for o in struct.unpack_from(f"{e}{count}I", data, where)]
            elif wipe_all or typ == 2 or tag in TIFF_META:
                data[where:where + size] = bytes(size)
        if not wipe_all and ifd + 6 + 12 * n <= len(data):
            todo.append((struct.unpack_from(e + "I", data, ifd + 2 + 12 * n)[0], False))  # the next page
    Path(path).write_bytes(data)


def _pdf(src, out):
    import pymupdf as fitz
    from .pdf_tools import _open
    doc = _open(src)
    # Only metadata: the hidden text layer of OCR'd scans is real content, so hidden_text stays off.
    doc.scrub(metadata=True, xml_metadata=True, thumbnails=True, javascript=True, attached_files=False,
              embedded_files=False, clean_pages=False, hidden_text=False, redactions=False,
              remove_links=False, reset_fields=False, reset_responses=False)
    doc.set_metadata({})
    for page in doc:
        for annot in page.annots():  # comment authors and dates (form fields aren't listed, their /T is their name)
            for key in ("T", "M", "CreationDate"):
                doc.xref_set_key(annot.xref, key, "null")
    for xref in range(1, doc.xref_length()):
        # XMP of pages and pictures, editor data (Illustrator/Photoshop "PieceInfo"), attachment dates
        for key in ("Metadata", "PieceInfo", "LastModified", "Params"):
            if doc.xref_get_key(xref, key)[0] != "null":
                doc.xref_set_key(xref, key, "null")
        if doc.xref_get_key(xref, "Filter")[1] in ("/DCTDecode", "[/DCTDecode]"):  # a JPEG photo, with its EXIF
            raw = doc.xref_stream_raw(xref)
            new = _jpeg(raw)
            if new != raw:
                parms = doc.xref_get_key(xref, "DecodeParms")
                doc.update_stream(xref, new, compress=False)  # this drops the filter keys, so put them back
                doc.xref_set_key(xref, "Filter", "/DCTDecode")
                if parms[0] != "null":
                    doc.xref_set_key(xref, "DecodeParms", parms[1])
    doc.xref_set_key(-1, "ID", "null")  # the document's permanent id; saving makes a fresh random one
    doc.save(out, garbage=4, deflate=True)
    if any(fitz.open(out).metadata.get(k) for k in ("author", "creator", "producer", "title", "subject", "keywords")):
        raise ConversionError("Some PDF metadata could not be removed.")


def _dropped(name):
    """Parts that are only metadata: custom properties, people who edited it, preview picture, SharePoint data,
    printer settings (the printer's network name), revision log."""
    return (name == "docProps/custom.xml" or name.startswith(("docProps/thumbnail", "customXml/"))
            or name.endswith(("/people.xml", "/revisionInfo.xml")) or "/printerSettings/" in name)


def _office_bytes(blob):
    zin = zipfile.ZipFile(io.BytesIO(blob))
    buf = io.BytesIO()
    with zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        dropped = [Path(n).name.encode() for n in zin.namelist() if _dropped(n)]
        for item in zin.infolist():
            name, data = item.filename, zin.read(item)
            low = name.lower()
            if _dropped(name):
                continue
            if name == "docProps/core.xml":
                data = EMPTY_CORE.encode()
            elif name == "docProps/app.xml":
                data = APP_TAGS.sub(b"", data)
            elif name.endswith(".rels") or name == "[Content_Types].xml":
                # drop references to the removed parts, or Office reports the file as damaged
                data = re.sub(rb"<(?:Relationship|Override)\b[^>]*/>",
                              lambda m: b"" if any(d in m.group(0) for d in dropped)
                              or b'/attachedTemplate"' in m.group(0) else m.group(0), data)
            elif name.endswith(".xml"):
                data = AUTHOR_ATTR.sub(lambda m: m.group(1) + b'=""', data)
                data = re.sub(rb"<author>[^<]*</author>", b"<author></author>", data)  # Excel comment authors
                data = EXCEL_PATH.sub(rb"\1", WORD_IDS.sub(b"", data))
                if PEOPLE_PARTS.search(name):
                    data = re.sub(rb'\b(name|displayName)="[^"]*"', rb'\1=""', data)
            elif low.endswith((".jpg", ".jpeg")):
                data = _jpeg(data)
            elif low.endswith(".png"):
                data = _png(data, PNG_KEEP - {b"eXIf"})
            elif low.endswith(EMBEDDED):
                data = _office_bytes(data)
            new = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))  # zip entry times are metadata too
            new.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(new, data)
    return buf.getvalue()


def _office(src, out):
    try:
        Path(out).write_bytes(_office_bytes(Path(src).read_bytes()))
    except zipfile.BadZipFile:
        raise ConversionError("This file could not be opened (it may be damaged or password-protected).")


def _image(src, out, opts):
    ext = Path(src).suffix.lower().lstrip(".")
    if ext == "bmp":
        Path(out).write_bytes(Path(src).read_bytes())  # BMP has no place to store metadata
        return
    if ext == "ico":
        Path(out).write_bytes(_ico(Path(src).read_bytes()))
        return
    # Keep the rotation and colour profile, or photos would show sideways or with shifted colours.
    run([require("exiftool"), "-q", "-q", "-all=", "-tagsfromfile", "@", "-Orientation", "-ICC_Profile",
         "-o", out, src], opts["_timeout"])
    if ext == "png":
        Path(out).write_bytes(_png(Path(out).read_bytes()))  # ExifTool keeps chunks it doesn't know
    elif ext in ("tif", "tiff"):
        _tiff(out)


def _media(src, out, opts):
    ffmpeg = require("ffmpeg")
    # Video, audio and subtitles only: cover art and data tracks (GPS logs, chapter titles) are left out.
    maps = ["-map", "0:V?", "-map", "0:a?", "-map", "0:s?"]
    probe = Path(ffmpeg).with_name("ffprobe.exe")
    if Path(src).suffix.lower() in (".mkv", ".webm") and probe.exists():
        # Matroska attachments: keep the fonts subtitles are drawn with (and their file name), drop pictures
        types = subprocess.run([str(probe), "-v", "error", "-select_streams", "t", "-show_entries",
                                "stream_tags=mimetype", "-of", "csv=p=0", str(src)], capture_output=True, text=True,
                               timeout=opts["_timeout"],
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.splitlines()
        fonts = [k for k, t in enumerate(types) if not t.startswith("image/")]
        for n, k in enumerate(fonts):
            maps += ["-map", f"0:t:{k}", f"-map_metadata:s:t:{n}", f"0:s:t:{k}"]
    run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", src, *maps,
         "-map_metadata", "-1", "-map_chapters", "-1", "-c", "copy", "-fflags", "+bitexact",
         "-flags:v", "+bitexact", "-flags:a", "+bitexact", out], opts["_timeout"])


def convert(src, out_dir, fmt, opts):
    from . import AUDIO, IMAGES, VIDEO
    out = _out(src, out_dir)
    ext = Path(src).suffix.lower().lstrip(".")
    ext = {"jpeg": "jpg", "tif": "tiff", "heif": "heic"}.get(ext, ext)
    if ext == "pdf":
        _pdf(src, out)
    elif ext in OFFICE:
        _office(src, out)
    elif ext in IMAGES:
        _image(src, out, opts)
    elif ext in VIDEO + AUDIO:
        _media(src, out, opts)
    else:
        raise ConversionError(f".{ext} files aren't supported for removing metadata.")
    return [out]
