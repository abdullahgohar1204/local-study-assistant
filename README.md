# Local Study Assistant (ADBMS & AI Lab Project)

An **offline-first, RAG-based study assistant** built for Advanced Database Management Systems (ADBMS) and AI Lab coursework. It ingests local academic notes (`.pdf` and `.pptx`), stores extracted text and 768-dimensional embeddings inside **PostgreSQL (`pgvector`)**, routes user prompts with a **TF-IDF + Logistic Regression** intent classifier (`question`, `quiz`, `chat`), retrieves grounded passages with page/slide citations using **hybrid vector + full-text search (RRF)**, generates and grades course-grounded quizzes, and tracks weak topics through SQL views.

---

## Key Features

- **100% Local & Offline:** Runs entirely on Arch Linux using **Ollama** (`qwen3.5:4b`, `embeddinggemma`) and PostgreSQL (`pgvector`)—no cloud APIs, external CDNs, or data leaving your machine.
- **Intent-Routed Assistant (AI Lab):** A TF-IDF + Logistic Regression classifier trained on `intents.csv` automatically routes each prompt to:
  - `question` → Grounded RAG over course notes with citations (`ask.py`)
  - `quiz` → Grounded MCQ quiz generation persisted to PostgreSQL (`quiz.py`)
  - `chat` → Brief conversational reply persisted without fake citations (`router.py`)
- **Course-Grounded Answers & Refusal Guard:** Answers strictly from the retrieved top-5 chunks, cites source **file name** and **page/slide number**, and refuses out-of-scope questions with `"I don't have information about this in your notes."`.
- **Hybrid Search in PostgreSQL:** Combines semantic similarity (`pgvector` cosine distance `<=>` + **HNSW** index) with full-text keyword search (`tsvector` + **GIN** index) using Reciprocal Rank Fusion (RRF, `k=60`).
- **Verifiable ADBMS Engineering:** 12-table 3NF-oriented schema, composite PKs, foreign keys with cascading deletes, `CHECK` constraints, `chunks_search` trigger, atomic transactions, B-tree/GIN/HNSW indexes with `EXPLAIN ANALYZE` notes, analytical views, least-privilege app DB role (`study_app`), and verified `pg_dump` backups.
- **Web Studio (No Build Step / Offline):** FastAPI serves both the REST/SSE API and a zero-dependency single-page web UI (`frontend/dist/`) featuring streaming chat, expandable citations, quiz generation/taking/grading, attempt history, weak-topic bars, and live intent testing.

---

## Tech Stack

| Layer                          | Technology                                                                         |
| :----------------------------- | :--------------------------------------------------------------------------------- |
| **Database & Vector Search**   | PostgreSQL 18.7 with `pgvector` (`vector(768)`), HNSW + GIN + B-tree indexes       |
| **Local LLM (Generation)**     | `qwen3.5:4b` via Ollama                                                            |
| **Embedding Model**            | `embeddinggemma` (768 dimensions) via Ollama                                       |
| **Intent Classifier (AI Lab)** | `scikit-learn` (`TfidfVectorizer` + `LogisticRegression`), persisted with `joblib` |
| **Backend API**                | Python 3.14, `psycopg` (v3), `ollama`, `pypdf`, `python-pptx`, FastAPI, Uvicorn    |
| **Web Frontend**               | Zero-dependency offline SPA (`frontend/dist/`) served by FastAPI (HTML/CSS/JS)     |
| **OS / Environment**           | Arch Linux (`systemd`-managed PostgreSQL, Python `.venv`)                          |

---

## Project Structure

```text
local-study-assistant/
├── .venv/                    # Python virtual environment (ignored by Git)
├── .gitignore                # Excludes notes/, *.pdf, models/*.joblib, backups/, *.dump
├── notes/                    # Raw PDF and PPTX lecture files (ignored by Git)
├── schema.sql                # Core 5 tables (users, courses, topics, documents, chunks)
├── schema2.sql               # Remaining 7 tables (chat, citations, quizzes, attempts)
├── indexes_and_views.sql     # B-tree FK, GIN FTS, HNSW vector indexes + 3 analytical views
├── app_role.sql              # Least-privilege runtime DB role (study_app)
├── backup_restore.sh         # Timestamped pg_dump (.dump + .sql) + pg_restore --list check
├── EXPLAIN_ANALYZE.md        # Recorded query plans & benchmark comparison notes
├── intents.csv               # Labeled intent dataset (question, quiz, chat) — untouched
├── models/                   # Trained intent_classifier.joblib (ignored) + intent_metrics.json
├── db.py                     # Shared psycopg connection helper (supports DATABASE_URL)
├── read_notes.py             # Text extraction & chunking dry-run script for PDF/PPTX
├── ingest.py                 # Ingests notes/, generates 768-d vectors, saves atomically
├── ask.py                    # RAG engine (vector & hybrid RRF search, streaming, citations)
├── chat.py                   # Original standalone Ollama chat prototype
├── quiz.py                   # Quiz generation, grading, attempt persistence, weak-topic queries
├── train_intent.py           # Trains TF-IDF + Logistic Regression classifier on intents.csv
├── router.py                 # Loads classifier and routes messages (CLI + API helper)
├── api.py                    # FastAPI backend + SSE streaming + static SPA serving
├── frontend/dist/            # Offline web app (index.html, styles.css, app.js)
└── README.md                 # Project documentation
```

> **Storage Note:** Raw PDF/PPTX files stay locally in `notes/`. PostgreSQL stores metadata, local paths (`documents.file_path`), extracted text chunks, `tsvector` keyword vectors, and 768-d embeddings.

---

## Current Ingestion & Database Status

All **12 tables** are created and active in `study_assistant` (owner: `abdullah`):

- **Ingested Documents (2 files, 79 chunks total, all with 768-d embeddings + `search_vector`):**
  - `notes/ADBMS-Week-08.pptx` — **49 chunks** (48 slides)
  - `notes/AI Week 7 - Searching BFS, DFS.pptx` — **30 chunks** (30 slides)
- **Existing Seed/Chat Data:** Preserved intact (`users`, `courses`, `chat_sessions`, `messages`, `message_sources`).
- **Trigger:** `chunks_search` (`BEFORE INSERT OR UPDATE` on `chunks`) populates `search_vector` via `tsvector_update_trigger('search_vector', 'pg_catalog.english', 'content')`.

---

## Database Schema Overview (All 12 Tables)

### Core Tables (`schema.sql`)

| Table       | Purpose                     | Key Columns & Constraints                                                                                                            |
| :---------- | :-------------------------- | :----------------------------------------------------------------------------------------------------------------------------------- |
| `users`     | Student/admin accounts      | `user_id` (PK), `name`, `email` (UNIQUE), `password_hash`, `role` (`CHECK` in `student`/`admin`)                                     |
| `courses`   | Courses owned by a user     | `course_id` (PK), `user_id` (FK → `users`, `ON DELETE CASCADE`), `title`                                                             |
| `topics`    | Course topics for analytics | `topic_id` (PK), `course_id` (FK → `courses`, `ON DELETE CASCADE`), `topic_name`                                                     |
| `documents` | Uploaded lecture metadata   | `document_id` (PK), `course_id` (FK), `file_name`, `file_path`, `file_type` (`pdf`/`pptx`), `metadata` (`JSONB`), `uploaded_at`      |
| `chunks`    | Searchable text passages    | `chunk_id` (PK), `document_id` (FK), `position`, `page_number`, `content`, `embedding` (`vector(768)`), `search_vector` (`tsvector`) |

### Chat, Citation & Quiz Tables (`schema2.sql`)

| Table             | Purpose                   | Key Columns & Constraints                                                                                                                                     |
| :---------------- | :------------------------ | :------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `chat_sessions`   | Groups conversation turns | `session_id` (PK), `user_id` (FK), `course_id` (FK), `started_at`                                                                                             |
| `messages`        | User/assistant turns      | `message_id` (PK), `session_id` (FK), `sender` (`user`/`assistant`), `content`, `created_at`                                                                  |
| `message_sources` | Citation link (M:N)       | `message_id` (FK), `chunk_id` (FK); **Composite PK `(message_id, chunk_id)`**                                                                                 |
| `quizzes`         | Quizzes per course        | `quiz_id` (PK), `course_id` (FK), `title`, `created_at`                                                                                                       |
| `questions`       | Generated MCQs            | `question_id` (PK), `quiz_id` (FK), `topic_id` (FK `ON DELETE SET NULL`), `chunk_id` (FK `ON DELETE SET NULL`), `text`, `options` (`JSONB`), `correct_option` |
| `attempts`        | Student quiz submissions  | `attempt_id` (PK), `quiz_id` (FK), `user_id` (FK), `score` (`CHECK >= 0`), `taken_at`                                                                         |
| `attempt_answers` | Per-question answers      | `attempt_id` (FK), `question_id` (FK), `selected_option`; **Composite PK `(attempt_id, question_id)`**                                                        |

### Analytical Views (`indexes_and_views.sql`)

- `v_document_stats` — document metadata with chunk counts and total slide/page count.
- `v_quiz_history` — attempts joined with quiz/course titles, user names, question count, and percentage score.
- `v_topic_performance` — per-topic accuracy and `needs_revision` flag (`accuracy < 70%`).

---

## Intent Classifier (AI Lab)

- **Dataset:** `intents.csv` (**429 lines**, no header row, parsed safely with `rsplit(",", 1)` because utterance texts contain unquoted commas; **428 valid samples** — `question`: 259, `chat`: 109, `quiz`: 60; 1 malformed line without a comma/label skipped without altering the file).
- **Pipeline (`train_intent.py`):**
  - `TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, lowercase=True, strip_accents="unicode")`
  - `LogisticRegression(max_iter=1000, class_weight="balanced", alpha=0.5, random_state=42)`
- **Measured Evaluation (Stratified 80/20 hold-out, 86 samples):**
  - **Test Accuracy:** **86.05%** (`0.8605`)
  - **5-Fold Stratified CV Accuracy:** **84.11% ± 2.70%** (folds: `[0.8721, 0.8372, 0.8023, 0.8235, 0.8706]`)
  - **Per-class F1:** `question` **0.8929** (recall 96.15%), `quiz` **0.9091** (precision 100.00%), `chat` **0.7368** (precision 87.50%)
  - **Confusion Matrix (Actual \ Predicted):**

    | Actual \ Pred | `chat` | `question` | `quiz` |
    | :--- | :---: | :---: | :---: |
    | `chat` | **14** | 8 | 0 |
    | `question` | 2 | **50** | 0 |
    | `quiz` | 0 | 2 | **10** |

- **Artifacts:** `models/intent_classifier.joblib` (ignored by Git) and `models/intent_metrics.json`.

---

## Indexes & Query Optimization

Applied via [`indexes_and_views.sql`](indexes_and_views.sql) and benchmarked in [`EXPLAIN_ANALYZE.md`](EXPLAIN_ANALYZE.md):

- **HNSW vector index:** `idx_chunks_embedding_hnsw` (`vector_cosine_ops`, `m=16, ef_construction=64`)
  - Measured (`enable_seqscan = off`, 79 rows): `0.841 ms` (`171` buffer hits) → **`0.522 ms` (`130` buffer hits)**
- **GIN full-text index:** `idx_chunks_search_vector_gin` on `chunks(search_vector)`
  - Measured (`enable_seqscan = off`): `Bitmap Index Scan`, **`13` buffer hits**
- **15 B-tree FK indexes:** Covering foreign-key columns across all 12 tables (composite PKs already cover `message_sources(message_id)` and `attempt_answers(attempt_id)`).

---

## Setup & Run Commands (Arch Linux)

### 1. Python Environment

```bash
source .venv/bin/activate
pip install ollama pypdf python-pptx "psycopg[binary]" scikit-learn joblib fastapi uvicorn
```

### 2. Ollama Models (Already Pulled)

```bash
ollama pull qwen3.5:4b
ollama pull embeddinggemma
ollama list
```

### 3. Database Indexes, Views & Least-Privilege Role

```bash
# Already applied to study_assistant (idempotent):
psql -d study_assistant -v ON_ERROR_STOP=1 -f indexes_and_views.sql

# Optional: create restricted runtime role 'study_app' (requires superuser):
sudo -u postgres psql -d study_assistant -v app_password='change_me_local_only' -f app_role.sql
```

### 4. Train Intent Classifier

```bash
.venv/bin/python train_intent.py
```

### 5. Run the Project

- **Full Web App (FastAPI + Offline UI):**
  ```bash
  .venv/bin/uvicorn api:app --host 127.0.0.1 --port 8000
  # Open http://127.0.0.1:8000 (API docs at http://127.0.0.1:8000/docs)
  ```
- **Run using the restricted `study_app` role (after applying `app_role.sql`):**
  ```bash
  DATABASE_URL="postgresql://study_app:change_me_local_only@127.0.0.1/study_assistant" \
    .venv/bin/uvicorn api:app --host 127.0.0.1 --port 8000
  ```
- **Intent-Routed Terminal Demo:**
  ```bash
  .venv/bin/python router.py
  ```
- **Original Single-Question RAG CLI (preserved):**
  ```bash
  .venv/bin/python ask.py
  ```
- **Ingest Additional Notes:**
  ```bash
  .venv/bin/python ingest.py "notes/your-file.pdf"
  ```

### 6. Backup & Restore Verification

```bash
./backup_restore.sh
```

Creates timestamped `backups/study_assistant_<timestamp>.dump` (custom gzip format) and `.sql` (plain SQL) files, then verifies the archive table of contents with `pg_restore --list`. To perform a full isolated restore test (as `postgres`):

```bash
sudo -u postgres createdb -O "$USER" study_assistant_restore_test
sudo -u postgres psql -d study_assistant_restore_test -c "CREATE EXTENSION IF NOT EXISTS vector;"
pg_restore -d study_assistant_restore_test --no-owner --no-acl backups/study_assistant_<timestamp>.dump
psql -d study_assistant_restore_test -c "\dt"
sudo -u postgres dropdb study_assistant_restore_test
```

---

## REST / SSE API Endpoints (`api.py`)

| Method | Path                          | Purpose                                                           |
| :----- | :---------------------------- | :---------------------------------------------------------------- |
| `GET`  | `/api/health`                 | DB connectivity, table counts, intent classifier status & metrics |
| `GET`  | `/api/documents`              | Ingested files from `v_document_stats`                            |
| `POST` | `/api/intent`                 | Classify intent (`question`, `quiz`, `chat`) + probabilities      |
| `POST` | `/api/chat`                   | Non-streaming intent-routed chat / RAG / quiz generation          |
| `POST` | `/api/chat/stream`            | SSE streaming endpoint for live UI tokens & citations             |
| `GET`  | `/api/sessions`               | Recent chat sessions with preview text                            |
| `GET`  | `/api/sessions/{id}/messages` | Messages + persisted source citations for a session               |
| `GET`  | `/api/quizzes`                | List quizzes with question & attempt counts                       |
| `POST` | `/api/quizzes/generate`       | Generate & persist grounded MCQs from course chunks               |
| `GET`  | `/api/quizzes/{id}`           | Fetch quiz questions & source metadata                            |
| `POST` | `/api/quizzes/{id}/attempts`  | Grade & persist `attempts` + `attempt_answers` atomically         |
| `GET`  | `/api/attempts`               | Attempt history from `v_quiz_history`                             |
| `GET`  | `/api/analytics/topics`       | Weak-topic accuracy from `v_topic_performance`                    |

---

## Scope & Limitations

- **Included:** Local PostgreSQL + `pgvector` schema (12 tables), PDF & PPTX ingestion, hybrid RRF search, grounded Q&A with slide/page citations, out-of-scope refusal, TF-IDF + Logistic Regression intent routing, grounded MCQ quizzes & grading, weak-topic analytics, FastAPI backend, offline web UI, least-privilege DB role, and verified `pg_dump` backups.
- **Not Included:** Mobile app, cloud hosting, OCR for scanned image-only PDFs, and fine-tuning a language model.
