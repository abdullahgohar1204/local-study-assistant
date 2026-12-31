"""
Main purpose: Answers a single question using RAG over your ingested lecture
notes—embedding the query with embeddinggemma, retrieving the top 5 chunks
from PostgreSQL via pgvector cosine distance (or hybrid vector + full-text RRF),
and streaming a grounded reply from qwen3.5:4b with source citations persisted
inside a single database transaction.
"""

from collections.abc import Iterator

from ollama import chat, embed  # Ollama client for embeddings and streaming chat

from db import connect

SYSTEM_PROMPT = (
    "Answer briefly using only the notes given. Do not guess or assume. "
    "If the notes don't contain the answer, reply exactly: "
    "I don't have information about this in your notes."
)
REFUSAL_TEXT = "I don't have information about this in your notes."
EMBED_MODEL = "embeddinggemma"
CHAT_MODEL = "qwen3.5:4b"


def embed_query(question: str) -> list[float]:
    """Embed a user query using EmbeddingGemma's search query prefix."""
    return embed(
        model=EMBED_MODEL,
        input=f"task: search result | query: {question}",
    )["embeddings"][0]


def retrieve_chunks(
    conn,
    question: str,
    limit: int = 5,
    mode: str = "vector",
    course_id: int | None = None,
) -> list[dict]:
    """Retrieve top chunks using pgvector cosine distance or hybrid RRF search."""
    vector_str = str(list(embed_query(question)))
    course_filter = "AND d.course_id = %s" if course_id is not None else ""
    course_params = (course_id,) if course_id is not None else ()

    if mode == "hybrid":
        sql = f"""
            WITH vec AS (
                SELECT c.chunk_id,
                       (c.embedding <=> %s::vector) AS distance,
                       ROW_NUMBER() OVER (ORDER BY c.embedding <=> %s::vector) AS vec_rank
                FROM chunks c
                JOIN documents d USING (document_id)
                WHERE c.embedding IS NOT NULL {course_filter}
                ORDER BY c.embedding <=> %s::vector
                LIMIT 20
            ),
            fts AS (
                SELECT c.chunk_id,
                       ts_rank_cd(c.search_vector, websearch_to_tsquery('english', %s)) AS fts_rank,
                       ROW_NUMBER() OVER (
                           ORDER BY ts_rank_cd(c.search_vector, websearch_to_tsquery('english', %s)) DESC
                       ) AS fts_rank_pos
                FROM chunks c
                JOIN documents d USING (document_id)
                WHERE c.search_vector @@ websearch_to_tsquery('english', %s) {course_filter}
                ORDER BY fts_rank DESC
                LIMIT 20
            ),
            fused AS (
                SELECT COALESCE(v.chunk_id, f.chunk_id) AS chunk_id,
                       v.distance,
                       COALESCE(f.fts_rank, 0.0) AS fts_rank,
                       (COALESCE(1.0 / (60 + v.vec_rank), 0.0)
                        + COALESCE(1.0 / (60 + f.fts_rank_pos), 0.0)) AS rrf_score
                FROM vec v
                FULL OUTER JOIN fts f USING (chunk_id)
            )
            SELECT d.file_name, c.page_number, c.content, c.chunk_id,
                   fu.distance, fu.fts_rank, fu.rrf_score
            FROM fused fu
            JOIN chunks c USING (chunk_id)
            JOIN documents d USING (document_id)
            ORDER BY fu.rrf_score DESC, fu.distance ASC NULLS LAST
            LIMIT %s
        """
        params = (
            vector_str,
            vector_str,
            *course_params,
            vector_str,
            question,
            question,
            question,
            *course_params,
            limit,
        )
        raw_rows = conn.execute(sql, params).fetchall()
        return [
            {
                "file_name": r[0],
                "page_number": r[1],
                "content": r[2],
                "chunk_id": r[3],
                "distance": round(float(r[4]), 4) if r[4] is not None else None,
                "fts_rank": round(float(r[5]), 4),
                "rrf_score": round(float(r[6]), 5),
            }
            for r in raw_rows
        ]

    sql = f"""
        SELECT d.file_name, c.page_number, c.content, c.chunk_id,
               (c.embedding <=> %s::vector) AS distance
        FROM chunks c
        JOIN documents d USING (document_id)
        WHERE c.embedding IS NOT NULL {course_filter}
        ORDER BY c.embedding <=> %s::vector
        LIMIT %s
    """
    params = (vector_str, *course_params, vector_str, limit)
    raw_rows = conn.execute(sql, params).fetchall()
    return [
        {
            "file_name": r[0],
            "page_number": r[1],
            "content": r[2],
            "chunk_id": r[3],
            "distance": round(float(r[4]), 4),
            "fts_rank": None,
            "rrf_score": None,
        }
        for r in raw_rows
    ]


def stream_rag_answer(question: str, chunks: list[dict]) -> Iterator[str]:
    """Stream a grounded answer token by token from qwen3.5:4b."""
    context = "\n\n".join(c["content"] for c in chunks)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Notes:\n{context}\n\nQuestion: {question}"},
    ]
    for part in chat(model=CHAT_MODEL, messages=messages, think=False, stream=True):
        yield part["message"]["content"]


def ensure_session(
    conn,
    session_id: int | None = None,
    user_id: int | None = None,
    course_id: int | None = None,
) -> int:
    """Return an existing chat session_id or create a new one."""
    if session_id is not None:
        exists = conn.execute(
            "SELECT session_id FROM chat_sessions WHERE session_id = %s",
            (session_id,),
        ).fetchone()
        if exists:
            return exists[0]

    if user_id is not None and course_id is not None:
        row = conn.execute(
            "INSERT INTO chat_sessions (user_id, course_id) VALUES (%s, %s) RETURNING session_id",
            (user_id, course_id),
        ).fetchone()
    else:
        row = conn.execute(
            """INSERT INTO chat_sessions (user_id, course_id)
               SELECT user_id, course_id FROM courses ORDER BY course_id LIMIT 1
               RETURNING session_id"""
        ).fetchone()
    if not row:
        raise ValueError("No course found in database. Run ingest.py first.")
    return row[0]


def save_exchange(
    conn,
    question: str,
    answer: str,
    chunks: list[dict],
    session_id: int | None = None,
    user_id: int | None = None,
    course_id: int | None = None,
) -> tuple[int, int]:
    """Persist chat_session (if new), user/assistant messages, and message_sources atomically."""
    with conn.transaction():
        sid = ensure_session(conn, session_id=session_id, user_id=user_id, course_id=course_id)
        add_sql = (
            "INSERT INTO messages (session_id, sender, content) "
            "VALUES (%s, %s, %s) RETURNING message_id"
        )
        conn.execute(add_sql, (sid, "user", question))
        reply_id = conn.execute(add_sql, (sid, "assistant", answer)).fetchone()[0]
        for chunk in chunks:
            conn.execute(
                "INSERT INTO message_sources (message_id, chunk_id) VALUES (%s, %s) "
                "ON CONFLICT DO NOTHING",
                (reply_id, chunk["chunk_id"]),
            )
    return sid, reply_id


def answer_question(
    question: str,
    limit: int = 5,
    mode: str = "hybrid",
    session_id: int | None = None,
    user_id: int | None = None,
    course_id: int | None = None,
) -> dict:
    """Run full RAG pipeline (retrieve -> generate -> persist) and return structured response."""
    with connect() as conn:
        chunks = retrieve_chunks(conn, question, limit=limit, mode=mode, course_id=course_id)
        if not chunks:
            answer = REFUSAL_TEXT
        else:
            answer = "".join(stream_rag_answer(question, chunks)).strip()
        sid, reply_id = save_exchange(
            conn,
            question=question,
            answer=answer,
            chunks=chunks,
            session_id=session_id,
            user_id=user_id,
            course_id=course_id,
        )
    return {
        "answer": answer,
        "sources": [
            {
                "chunk_id": c["chunk_id"],
                "file_name": c["file_name"],
                "page_number": c["page_number"],
                "snippet": c["content"][:240],
                "distance": c["distance"],
                "fts_rank": c["fts_rank"],
                "rrf_score": c["rrf_score"],
            }
            for c in chunks
        ],
        "session_id": sid,
        "message_id": reply_id,
        "search_mode": mode,
        "refused": answer.strip() == REFUSAL_TEXT,
    }


def main() -> None:
    """Preserve original single-question interactive CLI experience."""
    question = input("Ask about your notes: ")

    with connect() as conn:
        rows = retrieve_chunks(conn, question, limit=5, mode="vector")

        answer = ""
        for text in stream_rag_answer(question, rows):
            print(text, end="", flush=True)
            answer += text

        print("\n\nSources searched:")
        for r in rows:
            print(f"- {r['file_name']}, page/slide {r['page_number']}")

        save_exchange(conn, question=question, answer=answer, chunks=rows)


if __name__ == "__main__":
    main()
