"""
Main purpose: FastAPI backend for the Local Study Assistant web app.
Connects the TF-IDF + Logistic Regression intent router, hybrid RAG Q&A with
slide/page citations, grounded MCQ quiz generation & attempt grading, chat
session history, document stats, and weak-topic analytics—all backed by local
PostgreSQL (pgvector) and local Ollama models.
"""

import json
import re
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ask import REFUSAL_TEXT, is_refusal, retrieve_chunks, save_exchange, stream_rag_answer
from db import connect
from ingest import ingest_file_events, is_document_stored
from quiz import (
    generate_quiz,
    get_quiz,
    get_topic_performance,
    list_attempts,
    list_quizzes,
    submit_attempt,
)
from router import handle_chat, predict_intent, route_message

ROOT_DIR = Path(__file__).resolve().parent
NOTES_DIR = ROOT_DIR / "notes"
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
METRICS_PATH = ROOT_DIR / "models" / "intent_metrics.json"
ALLOWED_UPLOAD_EXTS = {".pdf", ".pptx"}
MAX_UPLOAD_BYTES = 100 * 1024 * 1024  # 100 MB
QUIZ_MSG_RE = re.compile(r"\(Quiz #(\d+)\)")

app = FastAPI(
    title="Local Study Assistant API",
    description="100% offline RAG, intent routing, and quiz tracking backed by PostgreSQL + pgvector and Ollama.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RouteRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: int | None = None
    search_mode: str = Field(default="hybrid", pattern="^(hybrid|vector)$")
    num_questions: int = Field(default=5, ge=1, le=10)
    override_intent: str | None = Field(default=None, pattern="^(chat|question|quiz)$")


class QuizGenerateRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=200)
    num_questions: int = Field(default=5, ge=1, le=10)
    title: str | None = None


class QuizSubmitRequest(BaseModel):
    answers: dict[int, str]


@app.get("/api/health")
def health():
    """Report database connectivity, row counts, and classifier status."""
    with connect() as conn:
        counts = conn.execute(
            """SELECT
                 (SELECT COUNT(*) FROM documents) AS documents,
                 (SELECT COUNT(*) FROM chunks) AS chunks,
                 (SELECT COUNT(*) FROM chat_sessions) AS sessions,
                 (SELECT COUNT(*) FROM messages) AS messages,
                 (SELECT COUNT(*) FROM quizzes) AS quizzes,
                 (SELECT COUNT(*) FROM attempts) AS attempts"""
        ).fetchone()
    metrics = None
    if METRICS_PATH.exists():
        metrics = json.loads(METRICS_PATH.read_text(encoding="utf-8"))
    return {
        "status": "ok",
        "database": "study_assistant",
        "counts": {
            "documents": counts[0],
            "chunks": counts[1],
            "chat_sessions": counts[2],
            "messages": counts[3],
            "quizzes": counts[4],
            "attempts": counts[5],
        },
        "intent_model_loaded": (ROOT_DIR / "models" / "intent_classifier.joblib").exists(),
        "intent_metrics": metrics,
    }


@app.get("/api/documents")
def get_documents():
    """List ingested documents and chunk counts from v_document_stats."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT document_id, course_title, file_name, file_type,
                      chunk_count, total_pages, uploaded_at
               FROM v_document_stats
               ORDER BY uploaded_at DESC"""
        ).fetchall()
    return [
        {
            "document_id": r[0],
            "course_title": r[1],
            "file_name": r[2],
            "file_type": r[3],
            "chunk_count": r[4],
            "total_pages": r[5],
            "uploaded_at": r[6].isoformat(),
        }
        for r in rows
    ]


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: int):
    """Transactionally delete a document, its chunks, dependent citations, and its file inside notes/."""
    with connect() as conn:
        with conn.transaction():
            doc = conn.execute(
                "SELECT document_id, file_name, file_path FROM documents WHERE document_id = %s",
                (document_id,),
            ).fetchone()
            if not doc:
                raise HTTPException(status_code=404, detail="Document not found")

            _, file_name, file_path = doc
            conn.execute(
                """DELETE FROM message_sources
                   WHERE chunk_id IN (SELECT chunk_id FROM chunks WHERE document_id = %s)""",
                (document_id,),
            )
            deleted_chunks = conn.execute(
                "DELETE FROM chunks WHERE document_id = %s",
                (document_id,),
            ).rowcount
            conn.execute(
                "DELETE FROM documents WHERE document_id = %s",
                (document_id,),
            )
            still_referenced = conn.execute(
                "SELECT 1 FROM documents WHERE file_path = %s LIMIT 1",
                (file_path,),
            ).fetchone()

    file_deleted = False
    if not still_referenced and file_path:
        notes_root = NOTES_DIR.resolve()
        raw_path = Path(file_path)
        candidate = (raw_path if raw_path.is_absolute() else ROOT_DIR / raw_path).resolve()
        try:
            candidate.relative_to(notes_root)
        except ValueError:
            candidate = None
        if candidate is not None and candidate.is_file():
            candidate.unlink(missing_ok=True)
            file_deleted = True

    return {
        "deleted": True,
        "document_id": document_id,
        "file_name": file_name,
        "deleted_chunks": deleted_chunks,
        "file_deleted": file_deleted,
    }


@app.post("/api/documents/upload")
async def upload_document(request: Request):
    """Save an uploaded PDF/PPTX file to notes/, skip duplicates, and stream ingest.py progress via SSE."""
    raw_name = unquote(request.headers.get("x-filename", "")).strip()
    if not raw_name or "/" in raw_name or "\\" in raw_name or ".." in raw_name:
        raise HTTPException(status_code=400, detail="Invalid or missing filename.")
    safe_name = Path(raw_name).name
    suffix = Path(safe_name).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix or 'none'}'. Only .pdf and .pptx files are allowed.",
        )

    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    target_path = NOTES_DIR / safe_name
    rel_path = f"notes/{safe_name}"

    # Check duplicate before reading/overwriting on disk
    with connect() as conn:
        if is_document_stored(conn, target_path, db_file_path=rel_path):
            def skipped_stream():
                payload = {
                    "type": "skipped",
                    "file_name": safe_name,
                    "file_path": rel_path,
                    "message": f"Skipped duplicate: '{safe_name}' is already ingested in the database.",
                }
                yield f"data: {json.dumps(payload)}\n\n"
            return StreamingResponse(skipped_stream(), media_type="text/event-stream")

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="File exceeds the 100 MB upload limit.")
    if not body:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    existed_before = target_path.exists()
    temp_path = NOTES_DIR / f".uploading_{safe_name}"
    temp_path.write_bytes(body)
    temp_path.replace(target_path)

    def event_stream():
        def emit(payload: dict) -> str:
            return f"data: {json.dumps(payload)}\n\n"

        yield emit(
            {
                "type": "progress",
                "stage": "save",
                "done": 0,
                "total": 0,
                "message": f"Saved {safe_name} to notes/. Starting ingestion...",
            }
        )
        try:
            for event in ingest_file_events(target_path, db_file_path=rel_path):
                yield emit(event)
        except Exception as exc:
            # Remove newly uploaded broken/empty file so user can retry cleanly
            if not existed_before and target_path.exists():
                target_path.unlink(missing_ok=True)
            yield emit({"type": "error", "message": f"Failed to ingest {safe_name}: {exc}"})

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/api/intent")
def classify_intent(req: RouteRequest):
    """Run the TF-IDF + Logistic Regression intent classifier on a message."""
    try:
        return predict_intent(req.message)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/chat")
def chat_endpoint(req: RouteRequest):
    """Classify intent and dispatch to RAG Q&A, Quiz generation, or Chat."""
    try:
        return route_message(
            message=req.message,
            session_id=req.session_id,
            search_mode=req.search_mode,
            num_questions=req.num_questions,
            override_intent=req.override_intent,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/chat/stream")
def chat_stream_endpoint(req: RouteRequest):
    """Stream SSE events for RAG questions (meta -> token* -> done), or single JSON events for quiz/chat."""
    try:
        classification = predict_intent(req.message)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    intent = req.override_intent or classification["intent"]

    def event_stream():
        def emit(payload: dict) -> str:
            return f"data: {json.dumps(payload)}\n\n"

        if intent == "quiz":
            yield emit({"type": "meta", "intent": intent, "classification": classification, "sources": []})
            try:
                quiz = generate_quiz(topic=req.message, num_questions=req.num_questions)
                msg = f"Generated a {quiz['question_count']}-question quiz: {quiz['title']} (Quiz #{quiz['quiz_id']})."
                with connect() as conn:
                    sid, reply_id = save_exchange(
                        conn,
                        question=req.message,
                        answer=msg,
                        chunks=[],
                        session_id=req.session_id,
                    )
                yield emit({"type": "token", "text": msg})
                yield emit(
                    {
                        "type": "done",
                        "intent": intent,
                        "quiz": quiz,
                        "sources": [],
                        "session_id": sid,
                        "message_id": reply_id,
                        "refused": False,
                    }
                )
            except ValueError as exc:
                msg = str(exc)
                with connect() as conn:
                    sid, reply_id = save_exchange(
                        conn,
                        question=req.message,
                        answer=msg,
                        chunks=[],
                        session_id=req.session_id,
                    )
                yield emit({"type": "token", "text": msg})
                yield emit(
                    {
                        "type": "done",
                        "intent": intent,
                        "quiz": None,
                        "sources": [],
                        "session_id": sid,
                        "message_id": reply_id,
                        "refused": True,
                    }
                )
            except Exception as exc:
                yield emit({"type": "error", "detail": str(exc)})
            return

        if intent == "chat":
            yield emit({"type": "meta", "intent": intent, "classification": classification, "sources": []})
            res = handle_chat(req.message, session_id=req.session_id)
            yield emit({"type": "token", "text": res["answer"]})
            yield emit(
                {
                    "type": "done",
                    "intent": intent,
                    "sources": [],
                    "session_id": res["session_id"],
                    "message_id": res["message_id"],
                    "refused": False,
                }
            )
            return

        # Grounded RAG streaming for 'question'
        with connect() as conn:
            chunks = retrieve_chunks(conn, req.message, limit=5, mode=req.search_mode)
            sources = [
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
            yield emit(
                {
                    "type": "meta",
                    "intent": intent,
                    "classification": classification,
                    "search_mode": req.search_mode,
                    "sources": [],
                }
            )
            if not chunks:
                answer = REFUSAL_TEXT
                yield emit({"type": "token", "text": answer})
            else:
                parts = []
                for tok in stream_rag_answer(req.message, chunks):
                    parts.append(tok)
                    yield emit({"type": "token", "text": tok})
                answer = "".join(parts).strip()

            refused = is_refusal(answer)
            if refused:
                chunks = []
                sources = []
            sid, reply_id = save_exchange(
                conn,
                question=req.message,
                answer=answer,
                chunks=chunks,
                session_id=req.session_id,
            )
            yield emit(
                {
                    "type": "done",
                    "intent": intent,
                    "sources": sources,
                    "session_id": sid,
                    "message_id": reply_id,
                    "refused": refused,
                }
            )

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.get("/api/sessions")
def get_sessions():
    """List recent chat sessions with message counts and preview text."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT cs.session_id, c.title AS course_title, cs.started_at,
                      COUNT(m.message_id)::INT AS message_count,
                      (SELECT m2.content FROM messages m2
                       WHERE m2.session_id = cs.session_id AND m2.sender = 'user'
                       ORDER BY m2.created_at ASC LIMIT 1) AS first_prompt
               FROM chat_sessions cs
               JOIN courses c ON c.course_id = cs.course_id
               LEFT JOIN messages m ON m.session_id = cs.session_id
               GROUP BY cs.session_id, c.title, cs.started_at
               ORDER BY cs.started_at DESC
               LIMIT 30"""
        ).fetchall()
    return [
        {
            "session_id": r[0],
            "course_title": r[1],
            "started_at": r[2].isoformat(),
            "message_count": r[3],
            "first_prompt": r[4] or "(empty session)",
        }
        for r in rows
    ]


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: int):
    """Transactionally delete a chat session and its dependent messages and citations."""
    with connect() as conn:
        with conn.transaction():
            exists = conn.execute(
                "SELECT session_id FROM chat_sessions WHERE session_id = %s",
                (session_id,),
            ).fetchone()
            if not exists:
                raise HTTPException(status_code=404, detail="Session not found")

            message_ids = [
                r[0]
                for r in conn.execute(
                    "SELECT message_id FROM messages WHERE session_id = %s",
                    (session_id,),
                ).fetchall()
            ]
            if message_ids:
                conn.execute(
                    "DELETE FROM message_sources WHERE message_id = ANY(%s)",
                    (message_ids,),
                )
            conn.execute(
                "DELETE FROM messages WHERE session_id = %s",
                (session_id,),
            )
            conn.execute(
                "DELETE FROM chat_sessions WHERE session_id = %s",
                (session_id,),
            )

    return {
        "deleted": True,
        "session_id": session_id,
        "deleted_messages": len(message_ids),
        "message_ids": message_ids,
    }


@app.get("/api/sessions/{session_id}/messages")
def get_session_messages(session_id: int):
    """Fetch all messages in a session along with their cited chunks."""
    with connect() as conn:
        rows = conn.execute(
            """SELECT m.message_id, m.sender, m.content, m.created_at
               FROM messages m
               WHERE m.session_id = %s
               ORDER BY m.created_at ASC, m.message_id ASC""",
            (session_id,),
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail="Session not found")

        result = []
        for mid, sender, content, created_at in rows:
            sources = []
            quiz_meta = None
            msg_intent = None
            refused = False
            if sender == "assistant":
                refused = is_refusal(content)
                if not refused:
                    srows = conn.execute(
                        """SELECT ch.chunk_id, d.file_name, ch.page_number, LEFT(ch.content, 240)
                           FROM message_sources ms
                           JOIN chunks ch ON ch.chunk_id = ms.chunk_id
                           JOIN documents d ON d.document_id = ch.document_id
                           WHERE ms.message_id = %s
                           ORDER BY d.file_name, ch.page_number""",
                        (mid,),
                    ).fetchall()
                    sources = [
                        {
                            "chunk_id": sr[0],
                            "file_name": sr[1],
                            "page_number": sr[2],
                            "snippet": sr[3],
                        }
                        for sr in srows
                    ]
                if refused:
                    sources = []
                    quiz_meta = None
                    msg_intent = (
                        "quiz"
                        if content.strip().lower().startswith("i don't have enough relevant notes about ")
                        or content.strip().lower().startswith("i don’t have enough relevant notes about ")
                        or "to create a quiz" in content.strip().lower()
                        else "question"
                    )
                elif sources:
                    msg_intent = "question"
                else:
                    match = QUIZ_MSG_RE.search(content)
                    if match:
                        msg_intent = "quiz"
                        qid = int(match.group(1))
                        qrow = conn.execute(
                            """SELECT q.quiz_id, q.title, COUNT(qn.question_id)::INT
                               FROM quizzes q
                               LEFT JOIN questions qn ON qn.quiz_id = q.quiz_id
                               WHERE q.quiz_id = %s
                               GROUP BY q.quiz_id, q.title""",
                            (qid,),
                        ).fetchone()
                        if qrow:
                            quiz_meta = {
                                "quiz_id": qrow[0],
                                "title": qrow[1],
                                "question_count": qrow[2],
                            }
                    else:
                        msg_intent = "chat"
            result.append(
                {
                    "message_id": mid,
                    "sender": sender,
                    "content": content,
                    "created_at": created_at.isoformat(),
                    "sources": sources,
                    "intent": msg_intent,
                    "quiz": quiz_meta,
                    "refused": refused,
                }
            )
    return result


@app.get("/api/quizzes")
def api_list_quizzes():
    return list_quizzes()


@app.post("/api/quizzes/generate")
def api_generate_quiz(req: QuizGenerateRequest):
    try:
        return generate_quiz(topic=req.topic, num_questions=req.num_questions, title=req.title)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/quizzes/{quiz_id}")
def api_get_quiz(quiz_id: int, include_answers: bool = False):
    quiz = get_quiz(quiz_id, include_answers=include_answers)
    if not quiz:
        raise HTTPException(status_code=404, detail="Quiz not found")
    return quiz


@app.post("/api/quizzes/{quiz_id}/attempts")
def api_submit_attempt(quiz_id: int, req: QuizSubmitRequest):
    try:
        return submit_attempt(quiz_id=quiz_id, answers=req.answers)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/attempts")
def api_list_attempts():
    return list_attempts()


@app.get("/api/analytics/topics")
def api_topic_performance():
    return get_topic_performance()


# Serve built React frontend statically (100% offline, single uvicorn process)
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/")
    def serve_index():
        return FileResponse(FRONTEND_DIST / "index.html")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found")
        candidate = FRONTEND_DIST / full_path
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
