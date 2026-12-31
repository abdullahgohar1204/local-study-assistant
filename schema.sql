/*
 * Main purpose: Defines the core relational + vector schema for the local RAG
 * study assistant in PostgreSQL (study_assistant), storing users, courses,
 * topics, uploaded PDF/PPTX lecture files, and chunked text with pgvector
 * embeddings (768-d) and tsvector keyword-search columns.
 */

-- Accounts and role-based access control
CREATE TABLE users (
    user_id SERIAL PRIMARY KEY,                                                      -- Auto-incrementing user identifier
    name TEXT NOT NULL,                                                               -- Display name
    email TEXT NOT NULL UNIQUE,                                                       -- Unique login/identity email
    password_hash TEXT NOT NULL,                                                      -- Hashed credential (never plain text)
    role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('student','admin'))          -- Restricts roles to student or admin
);

-- Courses owned by a user; deleting a user cascades to their courses
CREATE TABLE courses (
    course_id SERIAL PRIMARY KEY,                                                    -- Auto-incrementing course identifier
    user_id INT NOT NULL REFERENCES users ON DELETE CASCADE,                          -- Owner foreign key (defaults to users.user_id)
    title TEXT NOT NULL                                                               -- Course name (e.g., ADBMS, AI)
);

-- Syllabus/study topics within a course for organizing notes and quizzes
CREATE TABLE topics (
    topic_id SERIAL PRIMARY KEY,                                                     -- Auto-incrementing topic identifier
    course_id INT NOT NULL REFERENCES courses ON DELETE CASCADE,                        -- Parent course foreign key
    topic_name TEXT NOT NULL                                                          -- Topic label
);

-- Uploaded lecture files (.pdf / .pptx) linked to a course
CREATE TABLE documents (
    document_id SERIAL PRIMARY KEY,                                                  -- Auto-incrementing document identifier
    course_id INT NOT NULL REFERENCES courses ON DELETE CASCADE,                        -- Parent course foreign key
    file_name TEXT NOT NULL,                                                          -- Original filename
    file_path TEXT NOT NULL,                                                          -- Filesystem path used for deduplication
    file_type TEXT NOT NULL CHECK (file_type IN ('pdf','pptx')),                      -- Enforces supported ingestion formats
    metadata JSONB NOT NULL DEFAULT '{}',                                             -- Flexible extra attributes (e.g., week, slides)
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now()                                    -- Ingestion timestamp in UTC/timezone-aware form
);

-- Extracted text chunks with dense vector embeddings and full-text search vectors
CREATE TABLE chunks (
    chunk_id SERIAL PRIMARY KEY,                                                     -- Auto-incrementing chunk identifier
    document_id INT NOT NULL REFERENCES documents ON DELETE CASCADE,                    -- Parent document; cascades on re-ingest/delete
    position INT NOT NULL,                                                            -- 0-based order of the chunk within the file
    page_number INT NOT NULL,                                                         -- Source PDF page or PPTX slide number
    content TEXT NOT NULL,                                                            -- Raw chunk text passed to the LLM
    embedding vector(768),                                                            -- pgvector embedding (matches embeddinggemma dim)
    search_vector tsvector                                                            -- Populated by trigger for keyword/hybrid search
);
