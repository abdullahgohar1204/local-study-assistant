"""
Main purpose: Answers a single question using RAG over your ingested lecture
notes—embedding the query with embeddinggemma, retrieving the top 5 chunks
from PostgreSQL via pgvector cosine distance (or hybrid vector + keyword RRF
with OR-based rare-term matching), and streaming a grounded reply from
qwen3.5:4b with source citations persisted inside a single database transaction.
"""

import re
from collections.abc import Iterator

from ollama import chat, embed  # Ollama client for embeddings and streaming chat

from db import connect

SYSTEM_PROMPT = (
    "Answer briefly using only the notes given. Do not guess or assume. "
    "Use clean plain text or simple bullet points; do not use LaTeX $ math symbols "
    "(write O(b^s) or s instead of $O(b^s)$ or $s$). "
    "If the notes don't contain the answer, reply exactly: "
    "I don't have information about this in your notes."
)
REFUSAL_TEXT = "I don't have information about this in your notes."
EMBED_MODEL = "embeddinggemma"
CHAT_MODEL = "qwen3.5:4b"

# Common stopwords and conversational filler words ignored when building keyword queries
STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "brief", "briefly",
    "by", "can", "could", "create", "define", "describe", "did", "do", "does",
    "explain", "few", "for", "from", "give", "had", "has", "have", "hello", "hey",
    "hi", "how", "i", "if", "in", "into", "is", "it", "its", "just", "know", "let",
    "lets", "list", "make", "may", "me", "mean", "meaning", "means", "might", "more",
    "my", "note", "notes", "now", "of", "ok", "okay", "on", "or", "our", "out",
    "please", "question", "questions", "quick", "quiz", "quizzes", "say", "short",
    "shortly", "should", "show", "some", "stand", "stands", "tell", "test", "that",
    "the", "their", "them", "then", "there", "these", "they", "this", "those", "to",
    "today", "us", "using", "was", "we", "well", "were", "what", "whats", "when",
    "where", "which", "who", "whom", "whose", "why", "will", "with", "would", "write",
    "you", "your",
}


_REFUSAL_PATTERNS = (
    re.compile(
        r"\b(?:don['’]?t|do\s+not)\s+have\s+(?:any\s+|enough\s+)?(?:relevant\s+)?(?:information|info|details|notes)\s+about\b.{0,160}?\bin\s+(?:your|the)\s+(?:provided\s+)?notes\b",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r"\b(?:don['’]?t|do\s+not)\s+have\s+enough\s+relevant\s+notes\s+about\b.{0,160}?\bto\s+create\s+a\s+quiz\b",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r"\b(?:your|the)\s+(?:provided\s+)?notes\s+(?:don['’]?t|do\s+not)\s+contain\s+(?:any\s+|enough\s+)?(?:information|info|details)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r"\bbased\s+on\s+(?:the\s+|your\s+)?(?:provided\s+)?notes(?:\s+provided)?\b.{0,80}?\b(?:don['’]?t|do\s+not)\s+have\s+(?:any\s+|enough\s+)?(?:relevant\s+)?(?:information|info|details)\b",
        re.IGNORECASE | re.DOTALL,
    ),
)


def is_refusal(answer: str) -> bool:
    """Return True when the assistant refused because the notes lack the answer."""
    if not answer:
        return False
    text = answer.strip()
    normalized = text.rstrip(".!").lower()
    target = REFUSAL_TEXT.rstrip(".!").lower()
    if normalized == target:
        return True
    if len(text) > 400:
        return False
    return any(pattern.search(text) for pattern in _REFUSAL_PATTERNS)


def extract_keywords(text: str) -> list[str]:
    """Extract unique meaningful alphanumeric terms, handling possessives and punctuation."""
    # Remove possessives like IC's or BFS's before splitting
    cleaned = re.sub(r"['’]s\b", "", text, flags=re.IGNORECASE)
    tokens = re.findall(r"[A-Za-z0-9]+", cleaned)
    seen: set[str] = set()
    keywords: list[str] = []
    for tok in tokens:
        low = tok.lower()
        if low in STOP_WORDS:
            continue
        if len(low) == 1 and not low.isdigit():
            continue
        if low not in seen:
            seen.add(low)
            keywords.append(low)
    return keywords


def _build_keyword_tsquery(conn, keywords: list[str]) -> str | None:
    """Build a safe OR-joined PostgreSQL tsquery string from sanitized keywords."""
    if not keywords:
        return None
    parts: list[str] = []
    seen: set[str] = set()
    for kw in keywords:
        lexeme = conn.execute("SELECT plainto_tsquery('english', %s)::text", (kw,)).fetchone()[0]
        if lexeme and lexeme not in seen:
            seen.add(lexeme)
            parts.append(lexeme)
    if not parts:
        return None
    # Parenthesize each term in case plainto_tsquery produced a multi-token expression
    return " | ".join(f"({p})" for p in parts)


def _fts_candidates(
    conn,
    keywords: list[str],
    course_id: int | None = None,
    limit: int = 20,
) -> list[tuple[int, float, int]]:
    """Score chunks matching ANY keyword, boosting rare/important terms (IDF-style) and multi-term hits."""
    or_tsquery = _build_keyword_tsquery(conn, keywords)
    if not or_tsquery:
        return []

    course_filter = "AND d.course_id = %s" if course_id is not None else ""
    course_params = (course_id,) if course_id is not None else ()

    # Prepare one tsquery per keyword so rare terms like 'pga' outweigh common words like 'use'
    term_queries: list[str] = []
    for kw in keywords:
        tsq = conn.execute("SELECT plainto_tsquery('english', %s)::text", (kw,)).fetchone()[0]
        if tsq and tsq not in term_queries:
            term_queries.append(tsq)

    sql = f"""
        SELECT c.chunk_id,
               ts_rank_cd(c.search_vector, to_tsquery('english', %s)) AS base_rank,
               c.search_vector
        FROM chunks c
        JOIN documents d USING (document_id)
        WHERE c.search_vector @@ to_tsquery('english', %s) {course_filter}
    """
    rows = conn.execute(sql, (or_tsquery, or_tsquery, *course_params)).fetchall()
    if not rows:
        return []

    # Compute document frequency per keyword across matching corpus chunks (cheap for local DB)
    term_df: dict[str, int] = {}
    term_hits: dict[str, set[int]] = {}
    for tsq in term_queries:
        matched_ids = {
            r[0]
            for r in conn.execute(
                f"""SELECT c.chunk_id
                    FROM chunks c JOIN documents d USING (document_id)
                    WHERE c.search_vector @@ to_tsquery('english', %s) {course_filter}""",
                (tsq, *course_params),
            ).fetchall()
        }
        if matched_ids:
            term_df[tsq] = len(matched_ids)
            term_hits[tsq] = matched_ids

    total_chunks = max(
        conn.execute(
            f"SELECT COUNT(*) FROM chunks c JOIN documents d USING (document_id) WHERE 1=1 {course_filter}",
            course_params,
        ).fetchone()[0],
        1,
    )

    scored: list[tuple[int, float, int]] = []
    for chunk_id, base_rank, _ in rows:
        matched_count = 0
        idf_score = 0.0
        for tsq, ids in term_hits.items():
            if chunk_id in ids:
                matched_count += 1
                # Higher weight for rare terms (e.g., acronym 'pga' in 1 chunk)
                idf_score += total_chunks / (term_df[tsq] + 1.0)
        # Normalize IDF score while keeping base ts_rank_cd as a tie-breaker
        combined_score = idf_score + float(base_rank or 0.0)
        scored.append((chunk_id, combined_score, matched_count))

    scored.sort(key=lambda item: (item[2], item[1]), reverse=True)
    return scored[:limit]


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
        vec_rows = conn.execute(
            f"""SELECT c.chunk_id, (c.embedding <=> %s::vector) AS distance
                FROM chunks c
                JOIN documents d USING (document_id)
                WHERE c.embedding IS NOT NULL {course_filter}
                ORDER BY c.embedding <=> %s::vector
                LIMIT 20""",
            (vector_str, *course_params, vector_str),
        ).fetchall()
        vec_rank = {cid: idx + 1 for idx, (cid, _) in enumerate(vec_rows)}
        vec_dist = {cid: float(dist) for cid, dist in vec_rows}

        keywords = extract_keywords(question)
        fts_rows = _fts_candidates(conn, keywords, course_id=course_id, limit=20)
        fts_rank_pos = {cid: idx + 1 for idx, (cid, _, _) in enumerate(fts_rows)}
        fts_score_map = {cid: score for cid, score, _ in fts_rows}
        fts_match_map = {cid: cnt for cid, _, cnt in fts_rows}

        candidate_ids = list(dict.fromkeys([*vec_rank.keys(), *fts_rank_pos.keys()]))
        if not candidate_ids:
            return []

        # Reciprocal Rank Fusion (with slight boost for strong rare-keyword matches)
        fused: list[tuple[int, float]] = []
        for cid in candidate_ids:
            v_part = 1.0 / (60 + vec_rank[cid]) if cid in vec_rank else 0.0
            f_part = 1.35 / (60 + fts_rank_pos[cid]) if cid in fts_rank_pos else 0.0
            fused.append((cid, v_part + f_part))

        fused.sort(
            key=lambda item: (
                item[1],
                fts_match_map.get(item[0], 0),
                fts_score_map.get(item[0], 0.0),
                -(vec_dist.get(item[0], 9.9)),
            ),
            reverse=True,
        )
        top_ids = [cid for cid, _ in fused[:limit]]
        rrf_map = dict(fused)

        row_map = {
            r[3]: r
            for r in conn.execute(
                """SELECT d.file_name, c.page_number, c.content, c.chunk_id,
                          (c.embedding <=> %s::vector) AS distance
                   FROM chunks c
                   JOIN documents d USING (document_id)
                   WHERE c.chunk_id = ANY(%s)""",
                (vector_str, top_ids),
            ).fetchall()
        }
        return [
            {
                "file_name": row_map[cid][0],
                "page_number": row_map[cid][1],
                "content": row_map[cid][2],
                "chunk_id": cid,
                "distance": round(float(row_map[cid][4]), 4) if row_map[cid][4] is not None else None,
                "fts_rank": round(float(fts_score_map.get(cid, 0.0)), 4),
                "fts_matches": fts_match_map.get(cid, 0),
                "rrf_score": round(float(rrf_map.get(cid, 0.0)), 5),
            }
            for cid in top_ids
            if cid in row_map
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
            "fts_matches": 0,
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
    refused = is_refusal(answer)
    with conn.transaction():
        sid = ensure_session(conn, session_id=session_id, user_id=user_id, course_id=course_id)
        add_sql = (
            "INSERT INTO messages (session_id, sender, content) "
            "VALUES (%s, %s, %s) RETURNING message_id"
        )
        conn.execute(add_sql, (sid, "user", question))
        reply_id = conn.execute(add_sql, (sid, "assistant", answer)).fetchone()[0]
        # Never persist citations when the answer is an out-of-scope refusal
        if not refused:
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
        refused = is_refusal(answer)
        sid, reply_id = save_exchange(
            conn,
            question=question,
            answer=answer,
            chunks=[] if refused else chunks,
            session_id=session_id,
            user_id=user_id,
            course_id=course_id,
        )
    return {
        "answer": answer,
        "sources": (
            []
            if refused
            else [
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
            ]
        ),
        "session_id": sid,
        "message_id": reply_id,
        "search_mode": mode,
        "refused": refused,
    }


def main() -> None:
    """Preserve original single-question interactive CLI experience."""
    question = input("Ask about your notes: ")

    with connect() as conn:
        rows = retrieve_chunks(conn, question, limit=5, mode="hybrid")

        answer = ""
        for text in stream_rag_answer(question, rows):
            print(text, end="", flush=True)
            answer += text

        if not is_refusal(answer):
            print("\n\nSources searched:")
            for r in rows:
                print(f"- {r['file_name']}, page/slide {r['page_number']}")

        save_exchange(conn, question=question, answer=answer, chunks=rows)


if __name__ == "__main__":
    main()
