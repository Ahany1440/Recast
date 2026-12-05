from lxml import etree

from converters import pptx_fix

NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'


def test_english_rtl_paragraph_becomes_ltr_but_arabic_stays():
    root = etree.fromstring(f'<r {NS}><a:p><a:pPr rtl="1"/><a:r><a:t>-1</a:t></a:r></a:p>'
                            f'<a:p><a:pPr rtl="1"/><a:r><a:t>مثال</a:t></a:r></a:p><a:p><a:r><a:t>Example:</a:t></a:r></a:p></r>')
    assert pptx_fix._ltr_paragraphs(root)
    assert [p.get("rtl") for p in root.iter("{%s}pPr" % pptx_fix.A)] == ["0", "1", "0"]


def test_rtl_table_columns_reversed_and_mirrored():
    cell = ('<a:tc><a:txBody><a:p><a:r><a:t>{}</a:t></a:r></a:p></a:txBody><a:tcPr><a:lnL w="{}"/>'
            '<a:blipFill><a:blip/><a:stretch><a:fillRect l="{}" r="{}"/></a:stretch></a:blipFill></a:tcPr></a:tc>')
    root = etree.fromstring(f'<r {NS}><a:tbl><a:tblPr rtl="1"/><a:tblGrid><a:gridCol w="1"/><a:gridCol w="2"/></a:tblGrid>'
                            f'<a:tr>{cell.format("y2", 5, -1, -2)}{cell.format("age", 6, -3, -4)}</a:tr></a:tbl></r>')
    assert pptx_fix._ltr_tables(root)
    assert [c.get("w") for c in root.iter("{%s}gridCol" % pptx_fix.A)] == ["2", "1"]
    tcs = list(root.iter("{%s}tc" % pptx_fix.A))
    assert ["".join(tc.itertext()) for tc in tcs] == ["age", "y2"]
    assert [tc.find("a:tcPr/a:lnR", {"a": pptx_fix.A}).get("w") for tc in tcs] == ["6", "5"]
    rects = list(root.iter("{%s}fillRect" % pptx_fix.A))
    assert [(r.get("l"), r.get("r")) for r in rects] == [("-4", "-3"), ("-2", "-1")]
