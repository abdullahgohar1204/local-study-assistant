CREATE TABLE users (
    user_id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('student','admin'))
);
CREATE TABLE courses (
    course_id SERIAL PRIMARY KEY,
    user_id INT NOT NULL REFERENCES users ON DELETE CASCADE,
    title TEXT NOT NULL
);
CREATE TABLE topics (
    topic_id SERIAL PRIMARY KEY,
    course_id INT NOT NULL REFERENCES courses ON DELETE CASCADE,
    topic_name TEXT NOT NULL
);
CREATE TABLE documents (
    document_id SERIAL PRIMARY KEY,
    course_id INT NOT NULL REFERENCES courses ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_type TEXT NOT NULL CHECK (file_type IN ('pdf','pptx')),
    metadata JSONB NOT NULL DEFAULT '{}',
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE chunks (
    chunk_id SERIAL PRIMARY KEY,
    document_id INT NOT NULL REFERENCES documents ON DELETE CASCADE,
    position INT NOT NULL,
    page_number INT NOT NULL,
    content TEXT NOT NULL,
    embedding vector(768),
    search_vector tsvector
);