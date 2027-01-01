"""
Main purpose: Generates grounded multiple-choice quizzes from ingested lecture
chunks via local Ollama (qwen3.5:4b), persists quizzes/questions/topics in
PostgreSQL, grades student attempts atomically into attempts and attempt_answers,
and queries weak-topic analytics from the v_topic_performance view.
"""

import difflib
import json
import re

from ollama import chat

from ask import CHAT_MODEL, extract_keywords, retrieve_chunks
from db import connect

OPTION_KEYS = ("A", "B", "C", "D")
ACRONYMS = {
    "adbms", "ai", "api", "bfs", "bga", "bcnf", "csp", "db", "dfn", "dfs", "dip",
    "er", "fk", "fpga", "fts", "gin", "hnsw", "ic", "ics", "lga", "lqfp", "mcq",
    "msop", "pcb", "pga", "pk", "pmic", "qfn", "qfp", "rag", "rrf", "sip", "smd",
    "smt", "soic", "sop", "sql", "ssop", "tht", "tqfp", "tssop", "wlcsp", "zip",
    "3nf", "2nf", "1nf",
}
RELEVANT_VECTOR_DISTANCE = 0.62


def _format_topic_label(text: str) -> str:
    words = [
        w.upper() if w.lower() in ACRONYMS else w.capitalize()
        for w in text[:60].split()
    ]
    return " ".join(words) or "General Review"


def _extract_topic_label(prompt: str) -> str:
    """Extract only the topic from natural language quiz requests."""
    cleaned = prompt.strip()
    # Strip trailing punctuation and filler like "from my notes", "please"
    cleaned = re.sub(
        r"\s+(from|using|based on)\s+(my|the)\s+(notes|slides|pdf|pdfs|documents|lectures)\b.*$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+(please|pls|now|thanks|thank you)[?.!]*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[?.!]+$", "", cleaned).strip()

    # If the prompt explicitly names a quiz/mcq/test followed by a preposition, take what follows
    m = re.search(
        r"\b(?:mcqs?|multiple[- ]choice questions?|practice questions?|questions?|quiz(?:zes)?|test(?:\s+my\s+knowledge)?)\s+(?:me\s+)?(?:on|about|for|from|covering|of)\s+(.+)$",
        cleaned,
        flags=re.IGNORECASE,
    )
    if m:
        cleaned = m.group(1).strip()
    else:
        # Fallback: strip common leading command/conversational prefixes
        cleaned = re.sub(
            r"^(?:(?:now|ok|okay|hey|hi|well|so|please|pls|can you|could you|would you|let's|lets|i want(?:\s+you\s+to)?)\s+)*"
            r"(?:give me|generate|create|make|ask me|build|start|prepare|write|quiz me on|test me on|test my knowledge of)\s+",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"^(?:\d+\s+)?(?:a\s+|an\s+)?(?:short\s+|quick\s+|practice\s+)?(?:mcqs?|quiz|questions?)\s+(?:on|about|for|from|covering|of)\s+",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )

    # Remove possessive 's (e.g. IC's -> IC) and trailing punctuation
    cleaned = re.sub(r"['’]s\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[?.!,]+$", "", cleaned).strip()
    if not cleaned:
        return "General Review"
    return _format_topic_label(cleaned)


def _load_corpus_vocab(conn, course_id: int | None = None) -> set[str]:
    """Collect lowercase words present in ingested documents and chunk text for typo matching."""
    course_filter = "WHERE d.course_id = %s" if course_id is not None else ""
    params = (course_id,) if course_id is not None else ()
    rows = conn.execute(
        f"""SELECT d.file_name, c.content
            FROM chunks c
            JOIN documents d USING (document_id)
            {course_filter}""",
        params,
    ).fetchall()
    vocab: set[str] = set()
    for file_name, content in rows:
        for tok in re.findall(r"[A-Za-z0-9]+", f"{file_name} {content}"):
            if len(tok) >= 2:
                vocab.add(tok.lower())
    return vocab


def _correct_topic_typos(topic_label: str, vocab: set[str]) -> str:
    """Fix small typos in topic terms against words that actually appear in the notes."""
    if not vocab:
        return topic_label
    corrected_words: list[str] = []
    vocab_list = list(vocab)
    for word in topic_label.split():
        low = re.sub(r"[^a-z0-9]", "", word.lower())
        if len(low) >= 4 and low not in vocab:
            matches = difflib.get_close_matches(low, vocab_list, n=1, cutoff=0.75)
            if matches:
                corrected_words.append(matches[0])
                continue
        corrected_words.append(word)
    return _format_topic_label(" ".join(corrected_words))


def _filter_relevant_chunks(chunks: list[dict], topic_keywords: list[str]) -> list[dict]:
    """Keep only chunks that genuinely match the quiz topic (keyword hit or tight vector match)."""
    if not chunks:
        return []

    scored_kw: list[tuple[dict, int, bool]] = []
    vector_matched: list[dict] = []
    needed_all = len(topic_keywords)

    for c in chunks:
        fts_matches = int(c.get("fts_matches") or 0)
        dist = c.get("distance")
        haystack = f"{c['file_name']} {c['content']}".lower()
        exact_kw_hits = sum(
            1 for kw in topic_keywords if re.search(rf"\b{re.escape(kw)}\b", haystack)
        )
        matched_terms = max(fts_matches, exact_kw_hits)
        if matched_terms > 0:
            is_strong = (needed_all > 0 and matched_terms >= needed_all) or matched_terms >= 2
            scored_kw.append((c, matched_terms, is_strong))
        elif dist is not None and dist <= RELEVANT_VECTOR_DISTANCE:
            vector_matched.append(c)

    if scored_kw:
        strong_docs = {c["file_name"] for c, _, is_strong in scored_kw if is_strong}
        kept: list[dict] = []
        for c, matched_terms, is_strong in scored_kw:
            dist = c.get("distance")
            if is_strong:
                kept.append(c)
            elif strong_docs:
                # If a document matched all/multiple topic terms, skip stray single-word hits from unrelated docs
                if c["file_name"] in strong_docs and (dist is None or dist <= 0.72):
                    kept.append(c)
                elif dist is not None and dist <= RELEVANT_VECTOR_DISTANCE:
                    kept.append(c)
            elif dist is None or dist <= 0.72:
                kept.append(c)

        for c in vector_matched:
            if not strong_docs or c["file_name"] in strong_docs:
                kept.append(c)
        return kept

    return vector_matched


def _get_default_course_and_user(conn) -> tuple[int, int]:
    row = conn.execute(
        "SELECT course_id, user_id FROM courses ORDER BY course_id LIMIT 1"
    ).fetchone()
    if not row:
        raise ValueError("No course found in database. Run ingest.py first.")
    return row[0], row[1]


def _get_or_create_topic(conn, course_id: int, topic_name: str) -> int:
    row = conn.execute(
        "SELECT topic_id FROM topics WHERE course_id = %s AND LOWER(topic_name) = LOWER(%s) LIMIT 1",
        (course_id, topic_name),
    ).fetchone()
    if row:
        return row[0]
    return conn.execute(
        "INSERT INTO topics (course_id, topic_name) VALUES (%s, %s) RETURNING topic_id",
        (course_id, topic_name),
    ).fetchone()[0]


def _parse_quiz_json(raw: str, expected_count: int) -> list[dict]:
    """Parse and validate LLM JSON output into normalized MCQ dictionaries."""
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise ValueError("Model did not return valid JSON for quiz generation.")
        data = json.loads(match.group(0))

    raw_items = data.get("questions", []) if isinstance(data, dict) else data
    if not isinstance(raw_items, list):
        raise ValueError("Quiz JSON must contain a 'questions' list.")

    normalized: list[dict] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        q_text = str(item.get("question", "")).strip()
        raw_opts = item.get("options", {})
        correct = str(item.get("correct_option", "")).strip().upper()[:1]
        if isinstance(raw_opts, list) and len(raw_opts) == 4:
            opts = {k: str(v).strip() for k, v in zip(OPTION_KEYS, raw_opts)}
        elif isinstance(raw_opts, dict):
            opts = {k: str(raw_opts.get(k, "")).strip() for k in OPTION_KEYS}
        else:
            continue
        if not q_text or any(not v for v in opts.values()) or correct not in OPTION_KEYS:
            continue
        chunk_idx = item.get("chunk_index", 0)
        if not isinstance(chunk_idx, int):
            chunk_idx = 0
        normalized.append(
            {
                "question": q_text,
                "options": opts,
                "correct_option": correct,
                "chunk_index": chunk_idx,
            }
        )
        if len(normalized) >= expected_count:
            break

    if not normalized:
        raise ValueError("Could not parse any valid multiple-choice questions from model output.")
    return normalized


def generate_quiz(
    topic: str,
    num_questions: int = 5,
    course_id: int | None = None,
    title: str | None = None,
) -> dict:
    """Generate a grounded quiz from PostgreSQL chunks and persist it atomically."""
    num_questions = max(1, min(int(num_questions), 10))
    raw_topic_label = _extract_topic_label(topic)

    with connect() as conn:
        if course_id is None:
            course_id, _ = _get_default_course_and_user(conn)

        vocab = _load_corpus_vocab(conn, course_id=course_id)
        topic_label = _correct_topic_typos(raw_topic_label, vocab)
        quiz_title = title or f"{topic_label} Quiz"
        topic_keywords = extract_keywords(topic_label)

        candidate_chunks = retrieve_chunks(
            conn,
            topic_label,
            limit=10,
            mode="hybrid",
            course_id=course_id,
        )
        chunks = _filter_relevant_chunks(candidate_chunks, topic_keywords)[: max(5, min(num_questions * 2, 8))]
        if not chunks:
            raise ValueError(
                f"I don't have enough relevant notes about '{raw_topic_label}' to create a quiz."
            )

        numbered_notes = "\n\n".join(
            f"[Chunk {i}] ({c['file_name']}, slide/page {c['page_number']})\n{c['content']}"
            for i, c in enumerate(chunks)
        )

        system_prompt = (
            "You are a study quiz generator. Create multiple-choice questions strictly "
            "from the numbered lecture notes provided. Return ONLY valid JSON matching "
            'this schema: {"questions": [{"question": "...", "options": {"A": "...", '
            '"B": "...", "C": "...", "D": "..."}, "correct_option": "A", "chunk_index": 0}]}. '
            "Do not add facts outside the notes."
        )
        user_prompt = (
            f"Topic: {topic_label}\n"
            f"Generate exactly {num_questions} distinct multiple-choice questions.\n"
            f"Each question must have 4 options (A, B, C, D), exactly 1 correct_option letter, "
            f"and chunk_index pointing to the source chunk number (0 to {len(chunks) - 1}).\n\n"
            f"Notes:\n{numbered_notes}"
        )

        response = chat(
            model=CHAT_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            format="json",
            think=False,
        )
        items = _parse_quiz_json(response["message"]["content"], expected_count=num_questions)

        with conn.transaction():
            topic_id = _get_or_create_topic(conn, course_id, topic_label)
            quiz_row = conn.execute(
                "INSERT INTO quizzes (course_id, title) VALUES (%s, %s) RETURNING quiz_id, created_at",
                (course_id, quiz_title),
            ).fetchone()
            quiz_id, created_at = quiz_row[0], quiz_row[1]

            saved_questions = []
            for item in items:
                idx = item["chunk_index"]
                source_chunk = chunks[idx] if 0 <= idx < len(chunks) else chunks[0]
                qid = conn.execute(
                    """INSERT INTO questions (quiz_id, topic_id, chunk_id, text, options, correct_option)
                       VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                       RETURNING question_id""",
                    (
                        quiz_id,
                        topic_id,
                        source_chunk["chunk_id"],
                        item["question"],
                        json.dumps(item["options"]),
                        item["correct_option"],
                    ),
                ).fetchone()[0]
                saved_questions.append(
                    {
                        "question_id": qid,
                        "text": item["question"],
                        "options": item["options"],
                        "topic_id": topic_id,
                        "topic_name": topic_label,
                        "source": {
                            "chunk_id": source_chunk["chunk_id"],
                            "file_name": source_chunk["file_name"],
                            "page_number": source_chunk["page_number"],
                        },
                    }
                )

    return {
        "quiz_id": quiz_id,
        "course_id": course_id,
        "title": quiz_title,
        "topic": topic_label,
        "created_at": created_at.isoformat(),
        "question_count": len(saved_questions),
        "questions": saved_questions,
    }


def list_quizzes() -> list[dict]:
    """List all quizzes with question counts and attempt stats."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT q.quiz_id, q.course_id, c.title AS course_title, q.title, q.created_at,
                      COUNT(DISTINCT qn.question_id)::INT AS question_count,
                      COUNT(DISTINCT a.attempt_id)::INT AS attempt_count
               FROM quizzes q
               JOIN courses c ON c.course_id = q.course_id
               LEFT JOIN questions qn ON qn.quiz_id = q.quiz_id
               LEFT JOIN attempts a ON a.quiz_id = q.quiz_id
               GROUP BY q.quiz_id, q.course_id, c.title, q.title, q.created_at
               ORDER BY q.created_at DESC"""
        ).fetchall()
    return [
        {
            "quiz_id": r[0],
            "course_id": r[1],
            "course_title": r[2],
            "title": r[3],
            "created_at": r[4].isoformat(),
            "question_count": r[5],
            "attempt_count": r[6],
        }
        for r in rows
    ]


def get_quiz(quiz_id: int, include_answers: bool = False) -> dict | None:
    """Fetch a single quiz and its questions with source metadata."""
    with connect() as conn:
        qrow = conn.execute(
            """SELECT q.quiz_id, q.course_id, c.title, q.title, q.created_at
               FROM quizzes q
               JOIN courses c ON c.course_id = q.course_id
               WHERE q.quiz_id = %s""",
            (quiz_id,),
        ).fetchone()
        if not qrow:
            return None

        rows = conn.execute(
            """SELECT qn.question_id, qn.text, qn.options, qn.correct_option,
                      t.topic_id, t.topic_name,
                      ch.chunk_id, d.file_name, ch.page_number
               FROM questions qn
               LEFT JOIN topics t ON t.topic_id = qn.topic_id
               LEFT JOIN chunks ch ON ch.chunk_id = qn.chunk_id
               LEFT JOIN documents d ON d.document_id = ch.document_id
               WHERE qn.quiz_id = %s
               ORDER BY qn.question_id""",
            (quiz_id,),
        ).fetchall()

    questions = []
    for r in rows:
        item = {
            "question_id": r[0],
            "text": r[1],
            "options": r[2],
            "topic_id": r[4],
            "topic_name": r[5],
            "source": (
                {"chunk_id": r[6], "file_name": r[7], "page_number": r[8]}
                if r[6] is not None
                else None
            ),
        }
        if include_answers:
            item["correct_option"] = r[3]
        questions.append(item)

    return {
        "quiz_id": qrow[0],
        "course_id": qrow[1],
        "course_title": qrow[2],
        "title": qrow[3],
        "created_at": qrow[4].isoformat(),
        "question_count": len(questions),
        "questions": questions,
    }


def submit_attempt(quiz_id: int, answers: dict[int, str], user_id: int | None = None) -> dict:
    """Grade answers and persist attempts + attempt_answers inside a single transaction."""
    with connect() as conn:
        if user_id is None:
            _, user_id = _get_default_course_and_user(conn)

        rows = conn.execute(
            """SELECT qn.question_id, qn.text, qn.correct_option, t.topic_name,
                      d.file_name, ch.page_number
               FROM questions qn
               LEFT JOIN topics t ON t.topic_id = qn.topic_id
               LEFT JOIN chunks ch ON ch.chunk_id = qn.chunk_id
               LEFT JOIN documents d ON d.document_id = ch.document_id
               WHERE qn.quiz_id = %s
               ORDER BY qn.question_id""",
            (quiz_id,),
        ).fetchall()
        if not rows:
            raise ValueError(f"Quiz {quiz_id} not found or has no questions.")

        normalized_answers = {int(k): str(v).strip().upper()[:1] for k, v in answers.items()}
        feedback = []
        score = 0
        for qid, text, correct, topic_name, file_name, page_number in rows:
            selected = normalized_answers.get(qid, "")
            is_correct = selected == correct.strip().upper()[:1]
            if is_correct:
                score += 1
            feedback.append(
                {
                    "question_id": qid,
                    "text": text,
                    "selected_option": selected,
                    "correct_option": correct,
                    "is_correct": is_correct,
                    "topic_name": topic_name,
                    "source": (
                        {"file_name": file_name, "page_number": page_number}
                        if file_name
                        else None
                    ),
                }
            )

        with conn.transaction():
            attempt_id, taken_at = conn.execute(
                """INSERT INTO attempts (quiz_id, user_id, score)
                   VALUES (%s, %s, %s) RETURNING attempt_id, taken_at""",
                (quiz_id, user_id, score),
            ).fetchone()
            for item in feedback:
                if item["selected_option"]:
                    conn.execute(
                        """INSERT INTO attempt_answers (attempt_id, question_id, selected_option)
                           VALUES (%s, %s, %s)""",
                        (attempt_id, item["question_id"], item["selected_option"]),
                    )

    total = len(rows)
    return {
        "attempt_id": attempt_id,
        "quiz_id": quiz_id,
        "score": score,
        "total_questions": total,
        "accuracy_pct": round((score / total) * 100, 1) if total else 0.0,
        "taken_at": taken_at.isoformat(),
        "results": feedback,
    }


def list_attempts() -> list[dict]:
    """Return attempt history from the v_quiz_history analytical view."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT attempt_id, quiz_id, quiz_title, course_title, user_name,
                      score, total_questions, accuracy_pct, taken_at
               FROM v_quiz_history
               ORDER BY taken_at DESC"""
        ).fetchall()
    return [
        {
            "attempt_id": r[0],
            "quiz_id": r[1],
            "quiz_title": r[2],
            "course_title": r[3],
            "user_name": r[4],
            "score": r[5],
            "total_questions": r[6],
            "accuracy_pct": float(r[7]),
            "taken_at": r[8].isoformat(),
        }
        for r in rows
    ]


def get_topic_performance() -> list[dict]:
    """Return weak-topic analytics from the v_topic_performance analytical view."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT course_title, topic_id, topic_name, total_answered,
                      correct_count, accuracy_pct, needs_revision
               FROM v_topic_performance
               ORDER BY accuracy_pct ASC, total_answered DESC"""
        ).fetchall()
    return [
        {
            "course_title": r[0],
            "topic_id": r[1],
            "topic_name": r[2],
            "total_answered": r[3],
            "correct_count": r[4],
            "accuracy_pct": float(r[5]),
            "needs_revision": bool(r[6]),
        }
        for r in rows
    ]
