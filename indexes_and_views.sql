/*
 * Main purpose: Adds hybrid-search and foreign-key indexes plus analytical
 * views to the existing 12-table study_assistant database without modifying
 * or dropping any existing table or data.
 */

-- ============================================================================
-- 1. B-tree Indexes on Foreign Key Columns (speeds up JOINs & ON DELETE CASCADE)
-- ============================================================================
CREATE INDEX IF NOT EXISTS idx_courses_user_id ON courses (user_id);
CREATE INDEX IF NOT EXISTS idx_topics_course_id ON topics (course_id);
CREATE INDEX IF NOT EXISTS idx_documents_course_id ON documents (course_id);
CREATE INDEX IF NOT EXISTS idx_chunks_document_id ON chunks (document_id);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_user_id ON chat_sessions (user_id);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_course_id ON chat_sessions (course_id);
CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages (session_id);
-- message_sources(message_id) is already covered by PK (message_id, chunk_id)
CREATE INDEX IF NOT EXISTS idx_message_sources_chunk_id ON message_sources (chunk_id);
CREATE INDEX IF NOT EXISTS idx_quizzes_course_id ON quizzes (course_id);
CREATE INDEX IF NOT EXISTS idx_questions_quiz_id ON questions (quiz_id);
CREATE INDEX IF NOT EXISTS idx_questions_topic_id ON questions (topic_id);
CREATE INDEX IF NOT EXISTS idx_questions_chunk_id ON questions (chunk_id);
CREATE INDEX IF NOT EXISTS idx_attempts_quiz_id ON attempts (quiz_id);
CREATE INDEX IF NOT EXISTS idx_attempts_user_id ON attempts (user_id);
-- attempt_answers(attempt_id) is already covered by PK (attempt_id, question_id)
CREATE INDEX IF NOT EXISTS idx_attempt_answers_question_id ON attempt_answers (question_id);

-- ============================================================================
-- 2. Hybrid Search Indexes on chunks (Full-Text GIN + Semantic Vector HNSW)
-- ============================================================================
CREATE INDEX IF NOT EXISTS idx_chunks_search_vector_gin
  ON chunks USING gin (search_vector);

CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw
  ON chunks USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);

-- Refresh planner statistics after index creation
ANALYZE;

-- ============================================================================
-- 3. Analytical Views (Weak-Topic Tracking, Quiz History, Document Stats)
-- ============================================================================
CREATE OR REPLACE VIEW v_document_stats AS
SELECT
  d.document_id,
  d.course_id,
  c.title AS course_title,
  d.file_name,
  d.file_type,
  d.file_path,
  d.uploaded_at,
  COUNT(ch.chunk_id)::INT AS chunk_count,
  COALESCE(MAX(ch.page_number), 0)::INT AS total_pages
FROM documents d
JOIN courses c ON c.course_id = d.course_id
LEFT JOIN chunks ch ON ch.document_id = d.document_id
GROUP BY d.document_id, d.course_id, c.title, d.file_name, d.file_type, d.file_path, d.uploaded_at;

CREATE OR REPLACE VIEW v_quiz_history AS
SELECT
  a.attempt_id,
  a.quiz_id,
  q.title AS quiz_title,
  q.course_id,
  c.title AS course_title,
  a.user_id,
  u.name AS user_name,
  a.score,
  COUNT(qn.question_id)::INT AS total_questions,
  CASE
    WHEN COUNT(qn.question_id) = 0 THEN 0.0
    ELSE ROUND((a.score::NUMERIC / COUNT(qn.question_id)) * 100, 1)
  END AS accuracy_pct,
  a.taken_at
FROM attempts a
JOIN quizzes q ON q.quiz_id = a.quiz_id
JOIN courses c ON c.course_id = q.course_id
JOIN users u ON u.user_id = a.user_id
LEFT JOIN questions qn ON qn.quiz_id = q.quiz_id
GROUP BY a.attempt_id, a.quiz_id, q.title, q.course_id, c.title, a.user_id, u.name, a.score, a.taken_at;

CREATE OR REPLACE VIEW v_topic_performance AS
SELECT
  a.user_id,
  c.course_id,
  c.title AS course_title,
  t.topic_id,
  t.topic_name,
  COUNT(*)::INT AS total_answered,
  SUM(CASE WHEN aa.selected_option = qn.correct_option THEN 1 ELSE 0 END)::INT AS correct_count,
  ROUND(
    (SUM(CASE WHEN aa.selected_option = qn.correct_option THEN 1 ELSE 0 END)::NUMERIC / COUNT(*)) * 100,
    1
  ) AS accuracy_pct,
  (
    SUM(CASE WHEN aa.selected_option = qn.correct_option THEN 1 ELSE 0 END)::NUMERIC / COUNT(*)
  ) < 0.7 AS needs_revision
FROM attempt_answers aa
JOIN attempts a ON a.attempt_id = aa.attempt_id
JOIN questions qn ON qn.question_id = aa.question_id
JOIN quizzes qz ON qz.quiz_id = qn.quiz_id
JOIN courses c ON c.course_id = qz.course_id
JOIN topics t ON t.topic_id = qn.topic_id
GROUP BY a.user_id, c.course_id, c.title, t.topic_id, t.topic_name;
