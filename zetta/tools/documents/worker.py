"""One bounded child per parser or renderer. Input and output stay in its scratch dir."""
import json
import os
import resource
import subprocess
import sys
from pathlib import Path


def extract(path):
    ext = path.suffix.lower()
    if ext in (".md", ".txt"):
        return path.read_text("utf-8-sig")
    if ext == ".docx":
        from zipfile import ZipFile
        from defusedxml.ElementTree import fromstring
        with ZipFile(path) as archive:
            part = archive.getinfo("word/document.xml")
            if part.file_size > 12*1024**2:
                raise ValueError
            root = fromstring(archive.read(part))
        return "\n".join(
            "".join(t.text or "" for t in p.findall(".//{*}t")) for p in root.findall(".//{*}p"))
    if ext == ".pdf":
        cmd = ["pdftotext", "-enc", "UTF-8", "-nopgbrk", str(path), "-"]
    elif ext == ".doc":
        cmd = ["antiword", "-m", "UTF-8.txt", str(path)]
    else:
        raise ValueError
    return subprocess.check_output(cmd).decode("utf-8")


def render(fmt, sections):
    if fmt == "docx":
        from docx import Document
        doc = Document()
        for title, body in sections:
            doc.add_heading(title, 1)
            doc.add_paragraph(body)
        doc.save("result.docx")
    elif fmt == "pptx":
        import collections.abc
        from pptx import Presentation
        deck = Presentation()
        for title, body in sections:
            slide = deck.slides.add_slide(deck.slide_layouts[1])
            slide.shapes.title.text = title
            slide.placeholders[1].text = body
            from pptx.enum.text import MSO_AUTO_SIZE
            slide.placeholders[1].text_frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
        deck.save("result.pptx")
    elif fmt == "pdf":
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import SimpleDocTemplate, Paragraph
        from reportlab.lib.styles import ParagraphStyle
        from html import escape
        font = subprocess.check_output(["fc-match","-f","%{file}","DejaVu Sans"]).decode()
        pdfmetrics.registerFont(TTFont("Zam", font))
        story = []
        for title, body in sections:
            for value, size in [(title,18),(body,11)]:
                style = ParagraphStyle("Z",fontName="Zam",fontSize=size,leading=size*1.4,spaceAfter=12)
                story.append(Paragraph(escape(value).replace("\n","<br/>"),style))
        SimpleDocTemplate("result.pdf").build(story)
    else:
        raise ValueError


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (512*1024**2,)*2)
    resource.setrlimit(resource.RLIMIT_CPU, (6,6))
    resource.setrlimit(resource.RLIMIT_FSIZE, (16*1024**2,)*2)
    if os.getenv("ZAM_DOC_LIB"):
        sys.path.insert(0,os.environ["ZAM_DOC_LIB"])
    req = json.load(sys.stdin)
    if "input" in req:
        text = extract(Path(req["input"])).strip()
        if len(text)>2_000_000:
            raise ValueError
        Path("output.txt").write_text(text, encoding="utf-8")
    else:
        render(req["format"], req["sections"])
