import sys
from pathlib import Path
import psycopg
from ollama import embed
from pypdf import PdfReader
from pptx import Presentation


def read_pages(path):
    if path.suffix.lower() == ".pdf":
        return [p.extract_text() or "" for p in PdfReader(path).pages]
    return [
        "\n".join(s.text for s in slide.shapes if s.has_text_frame)
        for slide in Presentation(path).slides
    ]


def make_chunks(pages):
    for number, text in enumerate(pages, start=1):
        text = text.replace("\x00", "").strip()
        for i in range(0, len(text), 800):
            yield number, text[i : i + 1000]


with psycopg.connect("dbname=study_assistant", autocommit=True) as conn:
    user_id = conn.execute(
        """INSERT INTO users (name, email, password_hash)
           VALUES ('Abdullah', 'me@local', 'not-set')
           ON CONFLICT (email) DO UPDATE SET name = EXCLUDED.name
           RETURNING user_id"""
    ).fetchone()[0]
    row = conn.execute(
        "SELECT course_id FROM courses WHERE user_id = %s", (user_id,)
    ).fetchone()
    if not row:
        row = conn.execute(
            "INSERT INTO courses (user_id, title) VALUES (%s, 'My Notes') RETURNING course_id",
            (user_id,),
        ).fetchone()
    course_id = row[0]

    for path in map(Path, sys.argv[1:]):
        if conn.execute(
            "SELECT 1 FROM documents WHERE file_path = %s", (str(path),)
        ).fetchone():
            print("Already stored:", path.name)
            continue
        chunks = list(make_chunks(read_pages(path)))
        with conn.transaction():
            doc_id = conn.execute(
                """INSERT INTO documents (course_id, file_name, file_path, file_type)
                   VALUES (%s, %s, %s, %s) RETURNING document_id""",
                (course_id, path.name, str(path), path.suffix.lower()[1:]),
            ).fetchone()[0]
            for start in range(0, len(chunks), 16):
                batch = chunks[start : start + 16]
                vectors = embed(
                    model="embeddinggemma",
                    input=[f"title: none | text: {c}" for _, c in batch],
                )["embeddings"]
                for offset, ((page, content), vector) in enumerate(zip(batch, vectors)):
                    conn.execute(
                        """INSERT INTO chunks (document_id, position, page_number, content, embedding)
                           VALUES (%s, %s, %s, %s, %s::vector)""",
                        (doc_id, start + offset, page, content, str(list(vector))),
                    )
                print(path.name, start + len(batch), "/", len(chunks))
