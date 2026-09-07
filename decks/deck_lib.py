"""Shared helpers for filling the official SIH 2026 idea template with python-pptx."""
from __future__ import annotations

import os
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.oxml.ns import qn
from pptx.oxml import parse_xml

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "SIH2026-IDEA-Presentation-Format.pptx")

NAVY = RGBColor(0x1F, 0x3A, 0x5F)
ACCENT = RGBColor(0xC2, 0x50, 0x1B)
INK = RGBColor(0x1A, 0x1A, 0x1A)
MUTED = RGBColor(0x55, 0x5B, 0x66)
LIGHT = RGBColor(0xF3, 0xF4, 0xF6)
PALE = RGBColor(0xFB, 0xEF, 0xE9)
BORDER = RGBColor(0xC9, 0xCE, 0xD6)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

A_NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'

# --------------------------------------------------------------------------- deck
def open_template() -> Presentation:
    return Presentation(TEMPLATE)


def delete_slide(prs, idx):
    sldIdLst = prs.slides._sldIdLst
    sldId = list(sldIdLst)[idx]
    prs.part.drop_rel(sldId.rId)
    sldIdLst.remove(sldId)


def shape_by_name(slide, name):
    for sh in slide.shapes:
        if sh.name == name:
            return sh
    raise KeyError(name)


def move(shape, x, y, w=None, h=None):
    shape.left = Inches(x)
    shape.top = Inches(y)
    if w is not None:
        shape.width = Inches(w)
    if h is not None:
        shape.height = Inches(h)


# ------------------------------------------------------------------------ paragraphs
def para(runs, size=12, bold=False, color=INK, bullet=True, level=0, before=0, after=3,
         align=None, font="Arial", line_spacing=1.05, italic=False, char="•"):
    """Paragraph spec. `runs` is a str or a list of (text, overrides-dict) tuples."""
    return dict(runs=runs, size=size, bold=bold, color=color, bullet=bullet, level=level,
                before=before, after=after, align=align, font=font, line_spacing=line_spacing,
                italic=italic, char=char)


def lead(text, size=13, color=NAVY, before=5, after=2, bullet=False, **kw):
    """Pointer lead-in: bold navy, no bullet."""
    return para(text, size=size, bold=True, color=color, bullet=bullet, before=before, after=after, **kw)


def kv(label, value, size=12, label_color=NAVY, **kw):
    """Bullet with a bold lead-in label followed by regular text."""
    return para([(label, dict(bold=True, color=label_color)), (value, {})], size=size, **kw)


def _apply_para(p, spec):
    pPr = p._p.get_or_add_pPr()
    for child in list(pPr):
        pPr.remove(child)
    for k in list(pPr.attrib):
        del pPr.attrib[k]
    if spec["align"] is not None:
        p.alignment = spec["align"]
    p.line_spacing = spec["line_spacing"]
    p.space_before = Pt(spec["before"])
    p.space_after = Pt(spec["after"])
    lvl = spec["level"]
    if spec["bullet"]:
        marL = 0.17 + 0.22 * lvl
        pPr.set("marL", str(int(Inches(marL))))
        pPr.set("indent", str(int(Inches(-0.17))))
        pPr.append(parse_xml(f'<a:buFont {A_NS} typeface="Arial"/>'))
        pPr.append(parse_xml(f'<a:buChar {A_NS} char="{spec["char"]}"/>'))
    else:
        pPr.set("marL", str(int(Inches(0.22 * lvl))))
        pPr.set("indent", "0")
        pPr.append(parse_xml(f'<a:buNone {A_NS}/>'))
    runs = spec["runs"]
    if isinstance(runs, str):
        runs = [(runs, {})]
    for text, ov in runs:
        parts = text.split("\n")
        for k, part in enumerate(parts):
            if k > 0:
                p._p.append(parse_xml(f'<a:br {A_NS}/>'))
            r = p.add_run()
            r.text = part
            _style_run(r, ov, spec)
    epr = p._p.find(qn("a:endParaRPr"))
    if epr is not None:
        p._p.remove(epr)


def _style_run(r, ov, spec):
    f = r.font
    f.name = ov.get("font", spec["font"])
    f.size = Pt(ov.get("size", spec["size"]))
    f.bold = ov.get("bold", spec["bold"])
    f.italic = ov.get("italic", spec["italic"])
    f.color.rgb = ov.get("color", spec["color"])
    if ov.get("underline") is not None:
        f.underline = ov["underline"]
    if ov.get("href"):
        r.hyperlink.address = ov["href"]


def fill(tf, paras, anchor=MSO_ANCHOR.TOP, wrap=True, margins=(0.05, 0.03, 0.05, 0.03)):
    tf.clear()
    tf.word_wrap = wrap
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = anchor
    tf.margin_left, tf.margin_top, tf.margin_right, tf.margin_bottom = [Inches(m) for m in margins]
    first = tf.paragraphs[0]
    if first._p.pPr is not None:
        first._p.remove(first._p.pPr)
    for i, spec in enumerate(paras):
        p = first if i == 0 else tf.add_paragraph()
        _apply_para(p, spec)


def add_text(slide, x, y, w, h, paras, anchor=MSO_ANCHOR.TOP, fill_color=None, line=None,
             margins=(0.05, 0.03, 0.05, 0.03), name=None):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        tb.name = name
    if fill_color is not None:
        tb.fill.solid()
        tb.fill.fore_color.rgb = fill_color
    if line is not None:
        tb.line.color.rgb = line
        tb.line.width = Pt(0.75)
    fill(tb.text_frame, paras, anchor=anchor, margins=margins)
    return tb


# ---------------------------------------------------------------------------- shapes
def _plain(shape, fill_color=LIGHT, line_color=BORDER, line_w=0.75):
    shape.shadow.inherit = False
    if fill_color is None:
        shape.fill.background()
    else:
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill_color
    if line_color is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line_color
        shape.line.width = Pt(line_w)


def add_box(slide, x, y, w, h, paras, fill_color=LIGHT, line_color=BORDER, radius=0.10,
            anchor=MSO_ANCHOR.MIDDLE, margins=(0.06, 0.04, 0.06, 0.04), shape=MSO_SHAPE.ROUNDED_RECTANGLE):
    shp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        shp.adjustments[0] = radius
    _plain(shp, fill_color, line_color)
    fill(shp.text_frame, paras, anchor=anchor, margins=margins)
    return shp


def add_arrow(slide, x, y, w, h=0.16, color=ACCENT, direction="right"):
    kind = MSO_SHAPE.RIGHT_ARROW if direction == "right" else MSO_SHAPE.DOWN_ARROW
    ar = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    _plain(ar, color, None)
    return ar


def add_flow(slide, steps, x, y, w, h, gap=0.24, size=10, num_size=9, fills=None, text_colors=None,
             num_color=ACCENT, line_color=BORDER, numbered=True):
    """Row of rounded boxes joined by small arrows. `steps` = list of str (\\n allowed)."""
    n = len(steps)
    bw = (w - gap * (n - 1)) / n
    boxes = []
    for i, s in enumerate(steps):
        bx = x + i * (bw + gap)
        fc = (fills[i] if fills else LIGHT)
        tc = (text_colors[i] if text_colors else INK)
        paras = []
        if numbered:
            paras.append(para(f"{i + 1}", size=num_size, bold=True, color=num_color, bullet=False,
                              align=PP_ALIGN.CENTER, after=0, font="Consolas"))
        lines = s.split("\n")
        paras.append(para(lines[0], size=size, bold=True, color=tc, bullet=False, align=PP_ALIGN.CENTER, after=0,
                          line_spacing=1.0))
        for extra in lines[1:]:
            paras.append(para(extra, size=size - 1.5, color=(MUTED if tc == INK else tc), bullet=False,
                              align=PP_ALIGN.CENTER, after=0, line_spacing=1.0))
        boxes.append(add_box(slide, bx, y, bw, h, paras, fill_color=fc, line_color=line_color,
                             margins=(0.04, 0.03, 0.04, 0.03)))
        if i < n - 1:
            add_arrow(slide, bx + bw + 0.03, y + h / 2 - 0.08, gap - 0.06)
    return boxes


def add_kpi(slide, x, y, w, h, value, label, value_size=17, label_size=9, value_color=NAVY,
            fill_color=LIGHT, line_color=BORDER):
    return add_box(slide, x, y, w, h, [
        para(value, size=value_size, bold=True, color=value_color, bullet=False, align=PP_ALIGN.CENTER,
             font="Consolas", after=1, line_spacing=1.0),
        para(label, size=label_size, color=MUTED, bullet=False, align=PP_ALIGN.CENTER, after=0, line_spacing=1.0),
    ], fill_color=fill_color, line_color=line_color, margins=(0.04, 0.03, 0.04, 0.03))


def add_picture(slide, path, x, y, w=None, h=None, border=True):
    kw = {}
    if w is not None:
        kw["width"] = Inches(w)
    if h is not None:
        kw["height"] = Inches(h)
    pic = slide.shapes.add_picture(path, Inches(x), Inches(y), **kw)
    if border:
        pic.line.color.rgb = BORDER
        pic.line.width = Pt(0.75)
    return pic


def add_table(slide, x, y, col_widths, header, rows, size=10.5, header_size=11, row_h=0.34,
              header_fill=NAVY, zebra=(WHITE, LIGHT), first_col_bold=True, first_col_color=INK):
    n_rows, n_cols = len(rows) + 1, len(header)
    gf = slide.shapes.add_table(n_rows, n_cols, Inches(x), Inches(y), Inches(sum(col_widths)),
                                Inches(row_h * n_rows))
    tbl = gf.table
    tbl.first_row = True
    tbl.horz_banding = False
    for j, cw in enumerate(col_widths):
        tbl.columns[j].width = Inches(cw)
    for i in range(n_rows):
        tbl.rows[i].height = Inches(row_h)
        for j in range(n_cols):
            cell = tbl.cell(i, j)
            cell.margin_left = cell.margin_right = Inches(0.07)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if i == 0:
                cell.fill.fore_color.rgb = header_fill
                fill(cell.text_frame, [para(header[j], size=header_size, bold=True, color=WHITE, bullet=False,
                                            after=0, line_spacing=1.0)], margins=(0, 0, 0, 0))
            else:
                cell.fill.fore_color.rgb = zebra[(i - 1) % 2]
                txt = rows[i - 1][j]
                bold = first_col_bold and j == 0
                color = first_col_color if j == 0 else INK
                if isinstance(txt, list):
                    ps = [para(t, size=size, bold=bold, color=color, bullet=False, after=0, line_spacing=1.0)
                          for t in txt]
                else:
                    ps = [para(txt, size=size, bold=bold, color=color, bullet=False, after=0, line_spacing=1.0)]
                fill(cell.text_frame, ps, margins=(0, 0, 0, 0))
    return gf


# ------------------------------------------------------------------ template fields
def set_team_oval(slide, text="<Team Name>"):
    for sh in slide.shapes:
        if sh.has_text_frame and sh.text_frame.text.strip() == "Your Team Name":
            fill(sh.text_frame, [para(text, size=10.5, bold=True, color=NAVY, bullet=False, align=PP_ALIGN.CENTER,
                                      after=0, line_spacing=1.0)], anchor=MSO_ANCHOR.MIDDLE, margins=(0.02, 0.02, 0.02, 0.02))
            return sh
    raise KeyError("team oval not found")


def set_title(slide, text, size=24, x=1.95, w=8.6, y=0.0, h=1.2):
    t = slide.shapes.title
    move(t, x, y, w, h)
    fill(t.text_frame, [para(text, size=size, bold=True, color=INK, bullet=False, align=PP_ALIGN.CENTER,
                             font="Times New Roman", after=0, line_spacing=1.0)], anchor=MSO_ANCHOR.MIDDLE)
    return t


def fill_title_slide(slide, ps_id, ps_title, theme, category, team_id, team_name, size=16):
    tb = shape_by_name(slide, "TextBox 9")
    move(tb, 0.36, 2.2, 6.9, 3.4)
    rows = [
        ("Problem Statement ID – ", ps_id),
        ("Problem Statement Title- ", ps_title),
        ("Theme- ", theme),
        ("PS Category- ", category),
        ("Team ID- ", team_id),
        ("Team Name (Registered on portal)- ", team_name),
    ]
    paras = [para([(k, dict(bold=True)), (v, dict(bold=False))], size=size, bullet=True, after=7,
                  line_spacing=1.08) for k, v in rows]
    fill(tb.text_frame, paras)
    return tb


def get_body(slide):
    return shape_by_name(slide, "TextBox 8")
