from pathlib import Path
from pypdf import PdfReader
from pptx import Presentation

def read_pdf(path):
    return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)

def read_pptx(path):
    slides = Presentation(path).slides
    return "\n".join(shape.text for slide in slides for shape in slide.shapes if shape.has_text_frame)

readers = {".pdf": read_pdf, ".pptx": read_pptx}

for path in Path("notes").iterdir():
    reader = readers.get(path.suffix.lower())
    if reader:
        text = reader(path)
        chunks = [text[i:i + 1000] for i in range(0, len(text), 800)]
        print(path.name, "->", len(text), "characters,", len(chunks), "chunks")