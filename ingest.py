"""
Main purpose: Extracts text from PDF/PPTX lecture files, splits pages/slides
into overlapping chunks, generates 768-d embeddings with embeddinggemma, and
persists documents + chunks atomically into PostgreSQL. Reusable both as a CLI
script and by the FastAPI upload endpoint (with batch-by-batch progress events).
"""

import sys
from collections.abc import Iterator
from pathlib import Path

from ollama import embed
from pypdf import PdfReader
from pptx import Presentation

from db import connect

EMBED_MODEL = "embeddinggemma"
BATCH_SIZE = 16


def read_pages(path: Path) -> list[str]:
    if path.suffix.lower() == ".pdf":
        return [p.extract_text() or "" for p in PdfReader(path).pages]
    return [
        "\n".join(s.text for s in slide.shapes if s.has_text_frame)
        for slide in Presentation(path).slides
    ]


def make_chunks(pages: list[str]) -> Iterator[tuple[int, str]]:
    for number, text in enumerate(pages, start=1):
        text = text.replace("\x00", "").strip()
        for i in range(0, len(text), 800):
            yield number, text[i : i + 1000]


def ensure_default_user_and_course(conn) -> tuple[int, int]:
    user_id = conn.execute(
        """INSERT INTO users (name, email, password_hash)
           VALUES ('Abdullah', 'me@local', 'not-set')
           ON CONFLICT (email) DO UPDATE SET name = EXCLUDED.name
           RETURNING user_id"""
    ).fetchone()[0]
    row = conn.execute(
        "SELECT course_id FROM courses WHERE user_id = %s ORDER BY course_id LIMIT 1",
        (user_id,),
    ).fetchone()
    if not row:
        row = conn.execute(
            "INSERT INTO courses (user_id, title) VALUES (%s, 'My Notes') RETURNING course_id",
            (user_id,),
        ).fetchone()
    return user_id, row[0]


def is_document_stored(conn, file_path: Path, db_file_path: str | None = None) -> bool:
    """Check whether a document is already stored by path or filename."""
    rel_path = db_file_path if db_file_path is not None else str(file_path)
    return bool(
        conn.execute(
            "SELECT 1 FROM documents WHERE file_path = %s OR file_name = %s",
            (rel_path, file_path.name),
        ).fetchone()
    )


def ingest_file_events(path: Path, db_file_path: str | None = None) -> Iterator[dict]:
    """Ingest a single PDF/PPTX file using the same pipeline as the CLI, yielding progress events."""
    suffix = path.suffix.lower()
    if suffix not in (".pdf", ".pptx"):
        raise ValueError(f"Unsupported file type '{suffix}'. Only .pdf and .pptx files are allowed.")
    stored_path = db_file_path if db_file_path is not None else str(path)

    with connect(autocommit=True) as conn:
        _, course_id = ensure_default_user_and_course(conn)

        if is_document_stored(conn, path, db_file_path=stored_path):
            yield {
                "type": "skipped",
                "file_name": path.name,
                "file_path": stored_path,
                "message": f"Already stored: {path.name}",
            }
            return

        yield {
            "type": "progress",
            "stage": "extract",
            "done": 0,
            "total": 0,
            "message": f"Extracting text from {path.name}...",
        }
        pages = read_pages(path)
        chunks = list(make_chunks(pages))
        if not chunks:
            raise ValueError(
                f"No extractable text found in {path.name} (it may be empty or contain only scanned images)."
            )

        total = len(chunks)
        yield {
            "type": "progress",
            "stage": "embed",
            "done": 0,
            "total": total,
            "message": f"Extracted {len(pages)} pages/slides ({total} chunks). Generating embeddings...",
        }

        with conn.transaction():
            doc_id = conn.execute(
                """INSERT INTO documents (course_id, file_name, file_path, file_type)
                   VALUES (%s, %s, %s, %s) RETURNING document_id""",
                (course_id, path.name, stored_path, suffix[1:]),
            ).fetchone()[0]
            for start in range(0, total, BATCH_SIZE):
                batch = chunks[start : start + BATCH_SIZE]
                vectors = embed(
                    model=EMBED_MODEL,
                    input=[f"title: none | text: {c}" for _, c in batch],
                )["embeddings"]
                for offset, ((page, content), vector) in enumerate(zip(batch, vectors)):
                    conn.execute(
                        """INSERT INTO chunks (document_id, position, page_number, content, embedding)
                           VALUES (%s, %s, %s, %s, %s::vector)""",
                        (doc_id, start + offset, page, content, str(list(vector))),
                    )
                done = start + len(batch)
                yield {
                    "type": "progress",
                    "stage": "embed",
                    "done": done,
                    "total": total,
                    "message": f"Embedding & saving {path.name}: {done} / {total} chunks",
                }

        yield {
            "type": "done",
            "document_id": doc_id,
            "file_name": path.name,
            "file_path": stored_path,
            "file_type": suffix[1:],
            "total_pages": len(pages),
            "chunk_count": total,
            "message": f"Ingested {path.name} ({total} chunks from {len(pages)} pages/slides).",
        }


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python ingest.py <file1.pdf|pptx> [file2 ...]")
        return

    for path in map(Path, sys.argv[1:]):
        for event in ingest_file_events(path):
            if event["type"] == "skipped":
                print("Already stored:", event["file_name"])
            elif event["type"] == "progress" and event["stage"] == "embed" and event["done"] > 0:
                print(event["file_name"] if "file_name" in event else path.name, event["done"], "/", event["total"])


if __name__ == "__main__":
    main()
