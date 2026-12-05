"""Repairs a copy of a .pptx before LibreOffice reads it, for things LibreOffice draws wrong:
- English text in paragraphs marked right-to-left: "-1" came out "1-", "Example:" as ":Example";
- right-to-left tables: LibreOffice ignores the setting and shows the columns in reverse;
- one picture spread across table cells: LibreOffice squeezes the whole picture into every cell;
- EMF previews of embedded objects (a Word table on a slide): LibreOffice garbles their text,
  so Windows draws them to PNG instead."""
import ctypes
import io
import re
import zipfile
from pathlib import PurePosixPath

import numpy as np
from lxml import etree
from PIL import Image

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
IMAGE = R + "/image"
NS = {"a": A, "p": P, "r": R}
RTL_SCRIPT = re.compile("[֐-ࣿיִ-﷿ﹰ-ﻼ]")  # Hebrew, Arabic, Syriac, Thaana...
TEXT_PARTS = re.compile(r"ppt/(slides|slideLayouts|slideMasters)/\w+\.xml")
EMU_PER_INCH = 914400


def fix(src, dst):
    with zipfile.ZipFile(src) as z:
        parts = {i.filename: z.read(i) for i in z.infolist()}
    new_media = {}
    for name in [n for n in parts if TEXT_PARTS.fullmatch(n)]:
        root = etree.fromstring(parts[name])
        changed = _ltr_paragraphs(root)
        changed |= _ltr_tables(root)
        if name.startswith("ppt/slides/"):
            rels_name = f"ppt/slides/_rels/{PurePosixPath(name).name}.rels"
            rels = etree.fromstring(parts[rels_name])
            if _split_cell_pictures(root, rels, parts, new_media) | _redraw_ole_previews(root, rels, parts, new_media):
                parts[rels_name] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)
                changed = True
        if changed:
            parts[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    parts.update(new_media)
    if new_media and b'Extension="png"' not in parts["[Content_Types].xml"]:
        parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(
            b"<Default ", b'<Default Extension="png" ContentType="image/png"/><Default ', 1)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)


def _ltr_paragraphs(root):
    """Paragraphs with no right-to-left letters are made left-to-right (mixed decks keep their Arabic/Hebrew ones)."""
    changed = False
    for p in root.iter(f"{{{A}}}p"):
        text = "".join(p.itertext())
        if RTL_SCRIPT.search(text):
            continue
        ppr = p.find("a:pPr", NS)
        if ppr is None:
            ppr = etree.Element(f"{{{A}}}pPr")
            p.insert(0, ppr)
        if ppr.get("rtl") != "0":
            ppr.set("rtl", "0")
            changed = True
    return changed


def _ltr_tables(root):
    """Puts a right-to-left table's columns in the order PowerPoint shows them. Whole cells move, and
    what PowerPoint measures from the right edge in such tables (left/right borders, the slice of a
    picture spread across the cells) is mirrored."""
    changed = False
    for tbl in root.iter(f"{{{A}}}tbl"):
        tblpr = tbl.find("a:tblPr", NS)
        if tblpr is None or tblpr.get("rtl") != "1":
            continue
        # shortcut: tables with merged cells are left alone, reversing spans needs per-cell remapping
        if tbl.xpath(".//a:tc[@gridSpan or @hMerge]", namespaces=NS):
            continue
        grid = tbl.find("a:tblGrid", NS)
        cols = list(grid)
        for c in cols:
            grid.remove(c)
        grid.extend(reversed(cols))
        for tr in tbl.findall("a:tr", NS):
            cells = tr.findall("a:tc", NS)
            at = list(tr).index(cells[0]) if cells else 0
            for tc in cells:
                tr.remove(tc)
                for ln in tc.xpath("a:tcPr/a:lnL | a:tcPr/a:lnR", namespaces=NS):
                    ln.tag = f"{{{A}}}lnR" if ln.tag.endswith("lnL") else f"{{{A}}}lnL"
                for rect in tc.xpath("a:tcPr/a:blipFill/a:stretch/a:fillRect", namespaces=NS):
                    left, right = rect.get("l"), rect.get("r")
                    for k, v in (("l", right), ("r", left)):
                        rect.set(k, v) if v is not None else rect.attrib.pop(k, None)
            for i, tc in enumerate(reversed(cells)):
                tr.insert(at + i, tc)
        tblpr.set("rtl", "0")
        changed = True
    return changed


def _image(rels, rid, parts):
    rel = rels.find(f"{{{PR}}}Relationship[@Id='{rid}']")
    if rel is None or rel.get("TargetMode") == "External":
        return None, None
    path = str(PurePosixPath("ppt/slides", rel.get("Target"))).replace("ppt/slides/../", "ppt/")
    return rel, parts.get(path)


def _add_image(rels, png, new_media):
    n = len(new_media) + 1
    rid = f"rIdRecastFix{n}"
    new_media[f"ppt/media/recast-fix{n}.png"] = png
    etree.SubElement(rels, f"{{{PR}}}Relationship", Id=rid, Type=IMAGE, Target=f"../media/recast-fix{n}.png")
    return rid


def _png(im):
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _split_cell_pictures(root, rels, parts, new_media):
    """A table cell filled with a crop of a bigger picture gets its own cropped picture."""
    changed = False
    for blip_fill in root.xpath(".//a:tcPr/a:blipFill[a:stretch/a:fillRect]", namespaces=NS):
        rect = blip_fill.find("a:stretch/a:fillRect", NS)
        l, t, r, b = (int(rect.get(k, 0)) for k in "ltrb")
        if not (l or t or r or b):
            continue
        blip = blip_fill.find("a:blip", NS)
        _, data = _image(rels, blip.get(f"{{{R}}}embed"), parts)
        if data is None:
            continue
        im = Image.open(io.BytesIO(data))
        w, h = im.size
        # fillRect insets are in 1/1000 %; negative means the picture reaches past the cell
        box = (w * -l / (100000 - l - r), h * -t / (100000 - t - b),
               w * (100000 - l) / (100000 - l - r), h * (100000 - t) / (100000 - t - b))
        crop = im.crop(tuple(round(v) for v in box))
        blip.set(f"{{{R}}}embed", _add_image(rels, _png(crop), new_media))
        for k in "ltrb":
            rect.attrib.pop(k, None)
        changed = True
    return changed


def _redraw_ole_previews(root, rels, parts, new_media):
    changed = False
    for frame in root.xpath(".//p:graphicFrame[.//p:oleObj]", namespaces=NS):
        ext = frame.find("p:xfrm/a:ext", NS)
        width = int(int(ext.get("cx")) / EMU_PER_INCH * 200) if ext is not None else 2000
        for blip in frame.xpath(".//p:oleObj//a:blip", namespaces=NS):
            rel, data = _image(rels, blip.get(f"{{{R}}}embed"), parts)
            if data is None or data[40:44] != b" EMF":
                continue
            try:
                png = _png(emf_to_image(data, min(width, 4000)))
            except (OSError, ValueError):
                continue  # keep LibreOffice's own drawing rather than fail the conversion
            blip.set(f"{{{R}}}embed", _add_image(rels, png, new_media))
            changed = True
    return changed


def emf_to_image(data, width):
    """Draws an EMF with Windows GDI, on black and on white, to recover its transparency."""
    gdi = ctypes.windll.gdi32
    vp, i32 = ctypes.c_void_p, ctypes.c_int
    gdi.SetEnhMetaFileBits.restype = vp
    gdi.SetEnhMetaFileBits.argtypes = [ctypes.c_uint, ctypes.c_char_p]
    gdi.CreateCompatibleDC.restype = vp
    gdi.CreateCompatibleDC.argtypes = [vp]
    gdi.CreateDIBSection.restype = vp
    gdi.CreateDIBSection.argtypes = [vp, vp, ctypes.c_uint, ctypes.POINTER(vp), vp, ctypes.c_uint]
    gdi.SelectObject.argtypes = [vp, vp]
    gdi.PlayEnhMetaFile.argtypes = [vp, vp, vp]
    gdi.DeleteObject.argtypes = gdi.DeleteDC.argtypes = gdi.DeleteEnhMetaFile.argtypes = [vp]

    # EMF header bounds (rclFrame, in 0.01 mm) give the aspect ratio
    left, top, right, bottom = np.frombuffer(data, "<i4", 4, 24)
    height = max(1, round(width * (bottom - top) / max(1, right - left)))
    emf = gdi.SetEnhMetaFileBits(len(data), data)
    if not emf:
        raise ValueError("not an EMF")

    def draw(bg):
        bmi = (i32 * 10)(40, width, -height, 1 | (32 << 16))  # BITMAPINFOHEADER: 32-bit, top-down
        dc = gdi.CreateCompatibleDC(None)
        bits = vp()
        bmp = gdi.CreateDIBSection(dc, bmi, 0, ctypes.byref(bits), None, 0)
        if not bmp:
            gdi.DeleteDC(dc)
            raise OSError("CreateDIBSection failed")
        gdi.SelectObject(dc, bmp)
        ctypes.memset(bits, bg, width * height * 4)
        gdi.PlayEnhMetaFile(dc, emf, (i32 * 4)(0, 0, width, height))
        px = np.frombuffer(ctypes.string_at(bits, width * height * 4), np.uint8).reshape(height, width, 4)[..., 2::-1]
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(dc)
        return px.astype(np.float32)

    try:
        black, white = draw(0), draw(255)
    finally:
        gdi.DeleteEnhMetaFile(emf)
    alpha = 255 - (white - black).max(axis=2)
    rgb = np.where(alpha[..., None] > 0, black * 255 / np.maximum(alpha, 1)[..., None], 0)
    return Image.fromarray(np.dstack([rgb, alpha]).clip(0, 255).astype(np.uint8), "RGBA")
