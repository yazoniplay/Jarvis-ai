"""Create polished, editable PowerPoint presentations for J.A.R.V.I.S."""
import os
import re
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

NAVY = RGBColor(16, 43, 80)
BLUE = RGBColor(22, 127, 166)
CYAN = RGBColor(32, 191, 192)
PALE = RGBColor(232, 245, 249)
INK = RGBColor(31, 47, 62)
WHITE = RGBColor(255, 255, 255)


def validate_presentation(args):
    title = " ".join(str(args.get("title") or "").split()).strip()
    if not title or len(title) > 120:
        raise ValueError("Presentation title must contain 1–120 characters.")
    raw = args.get("slides")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 30:
        raise ValueError("Provide between 1 and 30 slides.")
    slides = []
    for index, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Slide {index} must be an object.")
        heading = " ".join(str(item.get("title") or "").split()).strip()
        if not heading or len(heading) > 120:
            raise ValueError(f"Slide {index} needs a title of 1–120 characters.")
        bullets = item.get("bullets", [])
        if not isinstance(bullets, list) or len(bullets) > 8:
            raise ValueError(f"Slide {index} can contain at most 8 bullet points.")
        clean = []
        for bullet in bullets:
            value = " ".join(str(bullet).split()).strip()
            if not value or len(value) > 500:
                raise ValueError(f"Slide {index} has an empty or overlong bullet.")
            clean.append(value)
        subtitle = " ".join(str(item.get("subtitle") or "").split()).strip()
        if len(subtitle) > 240:
            raise ValueError(f"Slide {index} subtitle is too long.")
        slides.append({"title": heading, "subtitle": subtitle, "bullets": clean})
    filename = re.sub(r"[^A-Za-z0-9 _-]", "", title).strip().replace(" ", "_")[:70] or "Presentation"
    return {"title": title, "slides": slides, "filename": filename + ".pptx"}


def _add_text(slide, text, x, y, w, h, size, color, bold=False):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    paragraph = frame.paragraphs[0]
    paragraph.text = text
    paragraph.font.name = "Aptos"
    paragraph.font.size = Pt(size)
    paragraph.font.bold = bold
    paragraph.font.color.rgb = color
    return shape


def create_presentation(args, output_dir):
    data = validate_presentation(args)
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, data["filename"])
    stem, ext = os.path.splitext(path)
    suffix = 2
    while os.path.exists(path):
        path = f"{stem}_{suffix}{ext}"
        suffix += 1

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    cover = prs.slides.add_slide(prs.slide_layouts[6])
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = NAVY
    accent = cover.shapes.add_shape(1, Inches(0), Inches(0), Inches(0.18), Inches(7.5))
    accent.fill.solid()
    accent.fill.fore_color.rgb = CYAN
    accent.line.fill.background()
    _add_text(cover, "J.A.R.V.I.S.  /  PRESENTATION", 0.9, 1.35, 10.8, 0.35, 13, CYAN, True)
    _add_text(cover, data["title"], 0.9, 2.15, 11.2, 1.65, 34, WHITE, True)
    if data["slides"][0]["subtitle"]:
        _add_text(cover, data["slides"][0]["subtitle"], 0.95, 4.0, 10.8, 0.9, 19, PALE)
    _add_text(cover, f"{len(data['slides'])} CONTENT SLIDES", 0.95, 6.55, 5.0, 0.3, 10, PALE, True)

    for number, item in enumerate(data["slides"], 1):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = WHITE
        bar = slide.shapes.add_shape(1, Inches(0), Inches(0), Inches(13.333), Inches(0.12))
        bar.fill.solid()
        bar.fill.fore_color.rgb = CYAN
        bar.line.fill.background()
        _add_text(slide, f"{number:02d}  /  {len(data['slides']):02d}", 11.55, 0.45, 1.0, 0.3, 10, BLUE, True)
        _add_text(slide, item["title"], 0.85, 0.72, 11.2, 0.8, 28, NAVY, True)
        if item["subtitle"]:
            _add_text(slide, item["subtitle"], 0.9, 1.58, 11.0, 0.55, 15, BLUE)
        if item["bullets"]:
            box = slide.shapes.add_textbox(
                Inches(1.0), Inches(2.15 if item["subtitle"] else 1.9),
                Inches(11.0), Inches(4.5))
            frame = box.text_frame
            frame.clear()
            frame.word_wrap = True
            frame.margin_left = Inches(0.08)
            frame.margin_right = Inches(0.08)
            for i, bullet in enumerate(item["bullets"]):
                paragraph = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
                paragraph.text = bullet
                paragraph.level = 0
                paragraph.font.name = "Aptos"
                paragraph.font.size = Pt(21)
                paragraph.font.color.rgb = INK
                paragraph.space_after = Pt(18)
                paragraph.bullet = True
        footer = slide.shapes.add_shape(1, Inches(0.85), Inches(7.08), Inches(11.65), Inches(0.015))
        footer.fill.solid()
        footer.fill.fore_color.rgb = PALE
        footer.line.fill.background()

    prs.save(path)
    check = Presentation(path)
    if len(check.slides) != len(data["slides"]) + 1:
        raise RuntimeError("The generated PowerPoint failed its slide-count verification.")
    return {"ok": True, "path": path, "filename": os.path.basename(path),
            "slides": len(check.slides), "format": "pptx"}
