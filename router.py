"""
Main purpose: Loads the trained TF-IDF + Logistic Regression intent classifier
(models/intent_classifier.joblib) and routes user messages to the right handler:
- 'question' -> Grounded RAG over PostgreSQL notes (ask.py)
- 'quiz'     -> Grounded MCQ quiz generation persisted to PostgreSQL (quiz.py)
- 'chat'     -> Brief conversational reply via qwen3.5:4b (persisted without citations)
"""

from datetime import date
from functools import lru_cache
from pathlib import Path

import joblib
from ollama import chat

from ask import CHAT_MODEL, answer_question, save_exchange
from db import connect
from quiz import generate_quiz

MODEL_PATH = Path(__file__).resolve().parent / "models" / "intent_classifier.joblib"


@lru_cache(maxsize=1)
def load_classifier():
    """Load and cache the trained scikit-learn Pipeline from disk."""
    if not MODEL_PATH.exists():
        raise FileNotFoundError(
            f"Intent classifier artifact not found at {MODEL_PATH}. "
            "Run: .venv/bin/python train_intent.py"
        )
    return joblib.load(MODEL_PATH)


def predict_intent(text: str) -> dict:
    """Predict intent label and class probabilities for a user message."""
    clf = load_classifier()
    pred = str(clf.predict([text])[0])
    probs = clf.predict_proba([text])[0]
    classes = [str(c) for c in clf.classes_]
    prob_map = {cls: round(float(p), 4) for cls, p in zip(classes, probs)}
    return {
        "intent": pred,
        "confidence": round(float(prob_map.get(pred, 0.0)), 4),
        "probabilities": prob_map,
    }


def handle_chat(
    message: str,
    session_id: int | None = None,
    user_id: int | None = None,
    course_id: int | None = None,
) -> dict:
    """Generate a concise conversational reply and persist messages with no citations."""
    today = date.today().strftime("%A, %d %B %Y")
    system_prompt = (
        f"You are a friendly local study assistant. Today is {today}. "
        "Reply briefly and helpfully. For course-specific questions, remind the "
        "user they can ask about their notes or request a quiz."
    )
    response = chat(
        model=CHAT_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": message},
        ],
        think=False,
    )
    answer = response["message"]["content"].strip()
    with connect() as conn:
        sid, reply_id = save_exchange(
            conn,
            question=message,
            answer=answer,
            chunks=[],
            session_id=session_id,
            user_id=user_id,
            course_id=course_id,
        )
    return {
        "answer": answer,
        "sources": [],
        "session_id": sid,
        "message_id": reply_id,
        "search_mode": None,
        "refused": False,
    }


def route_message(
    message: str,
    session_id: int | None = None,
    search_mode: str = "hybrid",
    num_questions: int = 5,
    override_intent: str | None = None,
) -> dict:
    """Classify a message and dispatch to question (RAG), quiz, or chat handler."""
    classification = predict_intent(message)
    intent = override_intent if override_intent in ("chat", "question", "quiz") else classification["intent"]

    if intent == "quiz":
        try:
            quiz = generate_quiz(topic=message, num_questions=num_questions)
        except ValueError as exc:
            answer = str(exc)
            with connect() as conn:
                sid, reply_id = save_exchange(
                    conn,
                    question=message,
                    answer=answer,
                    chunks=[],
                    session_id=session_id,
                )
            return {
                "intent": intent,
                "classification": classification,
                "answer": answer,
                "sources": [],
                "quiz": None,
                "session_id": sid,
                "message_id": reply_id,
                "search_mode": "hybrid",
                "refused": True,
            }
        answer = f"Generated a {quiz['question_count']}-question quiz: {quiz['title']} (Quiz #{quiz['quiz_id']})."
        with connect() as conn:
            sid, reply_id = save_exchange(
                conn,
                question=message,
                answer=answer,
                chunks=[],
                session_id=session_id,
            )
        return {
            "intent": intent,
            "classification": classification,
            "answer": answer,
            "sources": [],
            "quiz": quiz,
            "session_id": sid,
            "message_id": reply_id,
            "search_mode": "hybrid",
            "refused": False,
        }

    if intent == "chat":
        res = handle_chat(message, session_id=session_id)
        return {"intent": intent, "classification": classification, "quiz": None, **res}

    res = answer_question(message, limit=5, mode=search_mode, session_id=session_id)
    return {"intent": intent, "classification": classification, "quiz": None, **res}


def main() -> None:
    """Interactive terminal demo of the intent-routed study assistant."""
    print("Intent-Routed Local Study Assistant (type 'exit' to quit)")
    session_id = None
    while True:
        user_msg = input("\nYou: ").strip()
        if not user_msg:
            continue
        if user_msg.lower() == "exit":
            break
        result = route_message(user_msg, session_id=session_id)
        session_id = result.get("session_id") or session_id
        conf = result["classification"]["confidence"]
        print(f"[intent={result['intent']} confidence={conf:.2f}]")
        print(result["answer"])
        if result["sources"]:
            print("\nSources:")
            for s in result["sources"]:
                print(f"- {s['file_name']}, page/slide {s['page_number']}")
        if result.get("quiz"):
            q = result["quiz"]
            print(f"\nQuiz ID: {q['quiz_id']} ({q['question_count']} questions saved to DB)")
            for i, item in enumerate(q["questions"], 1):
                print(f"  {i}. {item['text']}")


if __name__ == "__main__":
    main()
