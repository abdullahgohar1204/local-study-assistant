# Local Study Assistant (ADBMS Project)

An **offline-first, RAG-based study assistant** built for an Advanced Database Management Systems (ADBMS) course. It ingests local academic notes (`.pdf` and `.pptx`), stores extracted text and 768-dimensional embeddings inside **PostgreSQL (`pgvector`)**, retrieves grounded passages with page/slide citations using hybrid vector + full-text search, and tracks student progress and weak topics via structured quizzes.

---

## Key Features

* **100% Local & Offline:** Runs entirely on Arch Linux using **Ollama** for inference and embeddings—no cloud APIs or external data sharing.
* **Course-Grounded Answers (RAG):** Answers are generated strictly from your uploaded course material, citing the source **document name** and **page/slide number**.
* **Hybrid Search in PostgreSQL:** Combines semantic similarity (`pgvector` + HNSW index) with keyword search (`tsvector` + GIN index) in a single database.
* **Verifiable ADBMS Engineering:** Demonstrates 3NF-oriented relational design, composite primary keys, foreign keys with cascading deletes, `CHECK` constraints, triggers, transactions, views, indexing benchmarks (`EXPLAIN ANALYZE`), role-based access control, and `pg_dump` backups/restores.
* **Quizzes & Weak-Topic Analytics:** Links quiz questions to courses, topics, and source chunks so SQL aggregation can highlight topics that need revision.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Database & Vector Search** | PostgreSQL with `pgvector` (`vector(768)`) |
| **Local LLM (Generation)** | `qwen3.5:4b` via Ollama |
| **Embedding Model** | `embeddinggemma` (768 dimensions) via Ollama |
| **Ingestion & Backend** | Python 3.x, `psycopg` (v3), `pypdf`, `python-pptx`, `ollama`, FastAPI (planned) |
| **Frontend** | React (planned) |
| **OS / Environment** | Arch Linux (`systemd`-managed PostgreSQL, Python `.venv`) |

---

## Project Structure

```text
local-study-assistant/
├── .venv/               # Python virtual environment (ignored by Git)
├── .gitignore           # Excludes notes/, *.pdf, pgdata/, node_modules/, dist/, build/
├── notes/               # Local folder for raw PDF and PPTX lecture files (ignored by Git)
├── schema.sql           # Core PostgreSQL + pgvector table definitions
├── chat.py              # Interactive Ollama chat prototype (qwen3.5:4b)
├── read_notes.py        # Text extraction & chunking prototype for PDF/PPTX
├── ingest.py            # Reads notes/, generates EmbeddingGemma vectors, saves to Postgres
└── README.md            # Project documentation
```

> **Storage Note:** Raw PDF and PPTX files stay in the local `notes/` folder. PostgreSQL stores file metadata, local file paths (`documents.file_path`), extracted text chunks, and vector embeddings—not raw binary files.

---

## Database Schema Overview

### Implemented Core Tables (`schema.sql`)

| Table | Purpose | Key Columns & Constraints |
| :--- | :--- | :--- |
| `users` | Student/admin accounts | `user_id` (PK), `name`, `email` (UNIQUE), `password_hash`, `role` (`CHECK` in `student`/`admin`) |
| `courses` | Courses owned by a user | `course_id` (PK), `user_id` (FK → `users`, `ON DELETE CASCADE`), `title` |
| `topics` | Course topics for analytics | `topic_id` (PK), `course_id` (FK → `courses`, `ON DELETE CASCADE`), `topic_name` |
| `documents` | Uploaded lecture file metadata | `document_id` (PK), `course_id` (FK), `file_name`, `file_path`, `file_type` (`pdf`/`pptx`), `metadata` (`JSONB`), `uploaded_at` |
| `chunks` | Searchable text passages | `chunk_id` (PK), `document_id` (FK), `position`, `page_number`, `content`, `embedding` (`vector(768)`), `search_vector` (`tsvector`) |

### Planned Tables (Chat, Citations & Quizzes)

| Table | Purpose | Key Columns & Constraints |
| :--- | :--- | :--- |
| `chat_sessions` | Groups conversation turns | `session_id` (PK), `user_id` (FK), `course_id` (FK), `started_at` |
| `messages` | Individual user/assistant messages | `message_id` (PK), `session_id` (FK), `sender`, `content`, `created_at` |
| `message_sources` | Traceability link (M:N) | `message_id` (FK), `chunk_id` (FK); **Composite PK `(message_id, chunk_id)`** |
| `quizzes` | Quizzes per course | `quiz_id` (PK), `course_id` (FK), `title`, `created_at` |
| `questions` | Generated quiz questions | `question_id` (PK), `quiz_id` (FK), `topic_id` (FK), `chunk_id` (FK), `text`, `options` (`JSONB`), `correct_option` |
| `attempts` | Student quiz attempts | `attempt_id` (PK), `quiz_id` (FK), `user_id` (FK), `score`, `taken_at` |
| `attempt_answers` | Answers inside an attempt | `attempt_id` (FK), `question_id` (FK), `selected_option`; **Composite PK `(attempt_id, question_id)`** |

---

## Setup Instructions (Arch Linux)

### 1. System Packages (PostgreSQL & `pgvector`)

Install PostgreSQL and `pgvector` globally via `pacman`:

```bash
sudo pacman -Syu postgresql pgvector
sudo -u postgres initdb -D /var/lib/postgres/data --auth-local=peer --auth-host=scram-sha-256
sudo systemctl enable --now postgresql
sudo -u postgres createuser "$USER"
sudo -u postgres createdb -O "$USER" study_assistant
sudo -u postgres psql -d study_assistant -c "CREATE EXTENSION vector;"
```

### 2. Ollama Models

Pull the local LLM and embedding model:

```bash
ollama pull qwen3.5:4b
ollama pull embeddinggemma
ollama list
```

> **Important:** Always use the same embedding model (`embeddinggemma`) for both ingesting chunks and embedding user queries so vector dimensions (`768`) and embedding space remain consistent.

### 3. Python Virtual Environment

```bash
source .venv/bin/activate
pip install ollama pypdf python-pptx "psycopg[binary]"
```

Verify the PostgreSQL driver is installed:

```bash
python -c "import psycopg; print(psycopg.__version__)"
```

*(If `psycopg-binary` wheels are unavailable for your Python version on Arch, ensure `libpq` / `pg_config` is installed and run `pip install psycopg` or use Arch's `python-psycopg` package.)*

### 4. Initialize Database Schema & Trigger

Run from the project root:

```bash
psql -d study_assistant -f schema.sql
psql -d study_assistant -c "\dt"
```

Create the automatic full-text search trigger on `chunks`:

```bash
psql -d study_assistant -c "
CREATE TRIGGER chunks_search
BEFORE INSERT OR UPDATE ON chunks
FOR EACH ROW
EXECUTE FUNCTION tsvector_update_trigger(
  search_vector, 'pg_catalog.english', content
);"
```

---

## Usage

### Test Note Extraction (Without Database)

Place `.pdf` or `.pptx` files in `notes/` and run:

```bash
python read_notes.py
```

### Ingest Notes into PostgreSQL

Reads each file page by page (or slide by slide), splits text into overlapping 1,000-character chunks (200-character overlap), generates 768-d embeddings with `embeddinggemma` in batches of 16, and saves the document + all its chunks inside a single transaction (`conn.transaction()`):

```bash
python ingest.py "notes/ADBMS-Week-08.pptx" "notes/AI Week 7 - Searching BFS, DFS.pptx"
```

### Interactive Chat Prototype

```bash
python chat.py
```

---

## ADBMS Features Demonstrated

* **Constraints & Integrity:** `UNIQUE` emails, `CHECK` constraints for roles and file types, composite PKs (`message_sources`, `attempt_answers`), and `ON DELETE CASCADE`.
* **Transactions:** Atomic ingestion per file—either the `documents` row and all its `chunks` commit together, or nothing is saved.
* **Triggers:** `chunks_search` automatically populates and refreshes `search_vector` (`tsvector`) on `INSERT`/`UPDATE`.
* **Indexing & Optimization (Planned):** B-tree indexes on foreign keys, GIN index on `search_vector`, HNSW index on `embedding`, evaluated with `EXPLAIN ANALYZE`.
* **Views & Analytical Queries (Planned):** Student/course progress views and join/aggregation queries to identify weak topics.
* **Security (Planned):** Separate admin and restricted application roles, hashed passwords, and parameterized SQL queries (`%s`).
* **Backup & Recovery (Planned):** Scheduled/manual `pg_dump` backups with a verified restore procedure.

---

## Scope & Limitations

* **Included:** Local user accounts, multiple courses/documents, PDF & PPTX ingestion, grounded Q&A with page/slide citations, chat history, quizzes, weak-topic reports, and fully offline operation after setup.
* **Not Included:** Cloud hosting, OCR for scanned image-only PDFs, and training/fine-tuning a language model.

---

## Roadmap

* \[x\] Configure Arch Linux environment, Ollama (`qwen3.5:4b`, `embeddinggemma`), and `.venv`
* \[x\] Install and configure PostgreSQL + `pgvector` (`study_assistant`)
* \[x\] Initialize core 5-table schema (`schema.sql`) and `read_notes.py`
* \[x\] Finalize ADBMS project proposal
* \[ \] Finish `psycopg` install, add `chunks_search` trigger, and run `ingest.py`
* \[ \] Add hybrid retrieval (vector + full-text search) and source citations to `chat.py`
* \[ \] Add chat & quiz tables (`chat_sessions`, `messages`, `message_sources`, `quizzes`, `questions`, `attempts`, `attempt_answers`)
* \[ \] Build FastAPI backend and React frontend
* \[ \] Add indexes, benchmark with `EXPLAIN ANALYZE`, create app DB role, and test `pg_dump` restore