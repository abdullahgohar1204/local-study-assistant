/*
 * Main purpose: Extends the study_assistant PostgreSQL schema with conversational
 * history, RAG citation tracking, and quiz/assessment tables—completing the
 * relational model for chat sessions, source attribution, generated questions,
 * and student attempt grading.
 */

-- Conversation threads tied to a specific user and course
CREATE TABLE chat_sessions (
  session_id SERIAL PRIMARY KEY,                                    -- Unique session identifier
  user_id INT NOT NULL REFERENCES users ON DELETE CASCADE,            -- Owner of the chat session
  course_id INT NOT NULL REFERENCES courses ON DELETE CASCADE,        -- Course scope for notes and retrieval
  started_at TIMESTAMPTZ NOT NULL DEFAULT now()                     -- Session start timestamp
);

-- Individual turns within a chat session (user prompts and assistant replies)
CREATE TABLE messages (
  message_id SERIAL PRIMARY KEY,                                    -- Unique message identifier
  session_id INT NOT NULL REFERENCES chat_sessions ON DELETE CASCADE, -- Parent chat session
  sender TEXT NOT NULL CHECK (sender IN ('user','assistant')),        -- Enforces valid message author
  content TEXT NOT NULL,                                            -- Raw message text
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()                     -- Creation timestamp for ordering
);

-- Many-to-many join linking assistant answers to the retrieved chunks cited
CREATE TABLE message_sources (
  message_id INT REFERENCES messages ON DELETE CASCADE,               -- Cited assistant message
  chunk_id INT REFERENCES chunks ON DELETE CASCADE,                   -- Referenced lecture chunk
  PRIMARY KEY (message_id, chunk_id)                                -- Prevents duplicate citations per message
);

-- Quiz definitions belonging to a course
CREATE TABLE quizzes (
  quiz_id SERIAL PRIMARY KEY,                                       -- Unique quiz identifier
  course_id INT NOT NULL REFERENCES courses ON DELETE CASCADE,        -- Parent course
  title TEXT NOT NULL,                                              -- Quiz label (e.g., Week 8 ADBMS Check)
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()                     -- Creation timestamp
);

-- Multiple-choice questions generated from course topics/chunks
CREATE TABLE questions (
  question_id SERIAL PRIMARY KEY,                                   -- Unique question identifier
  quiz_id INT NOT NULL REFERENCES quizzes ON DELETE CASCADE,          -- Parent quiz
  topic_id INT REFERENCES topics ON DELETE SET NULL,                  -- Optional syllabus topic (kept if topic removed)
  chunk_id INT REFERENCES chunks ON DELETE SET NULL,                  -- Optional source chunk (kept if chunk removed)
  text TEXT NOT NULL,                                               -- Question prompt
  options JSONB NOT NULL,                                           -- Choice set stored as JSON (e.g., array/map)
  correct_option TEXT NOT NULL                                      -- Expected answer key/value
);

-- Student quiz submissions and computed scores
CREATE TABLE attempts (
  attempt_id SERIAL PRIMARY KEY,                                    -- Unique attempt identifier
  quiz_id INT NOT NULL REFERENCES quizzes ON DELETE CASCADE,          -- Attempted quiz
  user_id INT NOT NULL REFERENCES users ON DELETE CASCADE,            -- Student who took the quiz
  score INT NOT NULL CHECK (score >= 0),                            -- Non-negative raw or percentage score
  taken_at TIMESTAMPTZ NOT NULL DEFAULT now()                       -- Submission timestamp
);

-- Per-question answers recorded inside a quiz attempt
CREATE TABLE attempt_answers (
  attempt_id INT REFERENCES attempts ON DELETE CASCADE,               -- Parent attempt
  question_id INT REFERENCES questions ON DELETE CASCADE,             -- Answered question
  selected_option TEXT NOT NULL,                                    -- Choice selected by the student
  PRIMARY KEY (attempt_id, question_id)                             -- One recorded answer per question per attempt
);
