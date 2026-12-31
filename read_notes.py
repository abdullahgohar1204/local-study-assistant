"""
Main purpose: Scans the local 'notes/' directory for PDF and PPTX lecture files,
extracts their text, splits each file into overlapping character chunks, and
prints character and chunk counts as a quick ingestion dry run.
"""

from pathlib import Path  # Cross-platform filesystem path handling
from pypdf import PdfReader  # PDF text extraction library
from pptx import Presentation  # PowerPoint (.pptx) parsing library


def read_pdf(path):
    """Extract and join text from every page of a PDF file."""
    return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)


def read_pptx(path):
    """Extract and join text from all text-bearing shapes across every slide."""
    slides = Presentation(path).slides
    return "\n".join(
        shape.text for slide in slides for shape in slide.shapes if shape.has_text_frame
    )


# Map lowercase file extensions to their corresponding text extractor function
readers = {".pdf": read_pdf, ".pptx": read_pptx}

# Iterate over entries in the 'notes' directory (non-recursive)
for path in Path("notes").iterdir():
    reader = readers.get(path.suffix.lower())
    if reader:
        text = reader(path)

        # Split into 1,000-character windows stepping by 800 (200-char overlap)
        chunks = [text[i : i + 1000] for i in range(0, len(text), 800)]

        # Report basic extraction stats without writing to PostgreSQL
        print(path.name, "->", len(text), "characters,", len(chunks), "chunks")
