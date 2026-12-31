/*
 * Main purpose: Creates a restricted least-privilege PostgreSQL role (study_app)
 * for runtime API/app access to study_assistant—preventing DDL changes,
 * truncation, or deletion of core tables like users, courses, documents, and chunks.
 *
 * Run as a superuser (since 'abdullah' has no CREATEROLE privilege):
 *   sudo -u postgres psql -d study_assistant -v app_password='change_me_local_only' -f app_role.sql
 */

-- Create the login role idempotently without elevated privileges
SELECT format(
  'CREATE ROLE study_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT PASSWORD %L',
  :'app_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'study_app')
\gexec

-- Revoke broad defaults from PUBLIC on database and schema
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON DATABASE study_assistant FROM PUBLIC;

-- Allow the app role to connect and resolve objects in schema public (no CREATE/DDL)
GRANT CONNECT ON DATABASE study_assistant TO study_app;
GRANT USAGE ON SCHEMA public TO study_app;

-- Read-only access to core identity, course, and ingested lecture tables
GRANT SELECT ON users, courses, documents, chunks TO study_app;

-- Read + Insert (no UPDATE/DELETE/TRUNCATE) on chat history, citations, quizzes, and attempts
GRANT SELECT, INSERT ON
  topics,
  chat_sessions,
  messages,
  message_sources,
  quizzes,
  questions,
  attempts,
  attempt_answers
TO study_app;

-- Allow serial/identity sequences for tables that study_app can INSERT into
GRANT USAGE, SELECT ON SEQUENCE
  topics_topic_id_seq,
  chat_sessions_session_id_seq,
  messages_message_id_seq,
  quizzes_quiz_id_seq,
  questions_question_id_seq,
  attempts_attempt_id_seq
TO study_app;

-- Read access to analytical views
GRANT SELECT ON v_document_stats, v_quiz_history, v_topic_performance TO study_app;
