import { useCallback, useEffect, useState } from "react";
import { apiJson } from "../lib/api";
import { buildShuffledOptionMap } from "../lib/quiz";
import {
  IconCheck,
  IconQuiz,
  IconShuffle,
  IconSparkle,
} from "./Icons";
import { EmptyState, ErrorBanner, LoadingState } from "./Feedback";

function fmtDate(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString();
}

export default function QuizzesTab({
  requestedQuizId,
  onClearRequestedQuiz,
  onRefreshSidebar,
}) {
  const [quizzes, setQuizzes] = useState([]);
  const [attempts, setAttempts] = useState([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState("");

  const [topic, setTopic] = useState("");
  const [numQuestions, setNumQuestions] = useState(5);
  const [generating, setGenerating] = useState(false);
  const [genMessage, setGenMessage] = useState(null); // { kind, text }

  const [activeQuiz, setActiveQuiz] = useState(null);
  const [shuffledOptions, setShuffledOptions] = useState({});
  const [selections, setSelections] = useState({});
  const [attemptResult, setAttemptResult] = useState(null);
  const [loadingQuiz, setLoadingQuiz] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [quizError, setQuizError] = useState("");

  const loadQuizzesAndAttempts = useCallback(async () => {
    setLoadingList(true);
    setListError("");
    try {
      const [quizData, attemptData] = await Promise.all([
        apiJson("/api/quizzes"),
        apiJson("/api/attempts"),
      ]);
      setQuizzes(quizData);
      setAttempts(attemptData);
    } catch (err) {
      setListError(err.message);
    } finally {
      setLoadingList(false);
    }
  }, []);

  const openQuiz = useCallback(async (quizId) => {
    setLoadingQuiz(true);
    setQuizError("");
    setAttemptResult(null);
    setSelections({});
    try {
      const quiz = await apiJson(`/api/quizzes/${quizId}`);
      setActiveQuiz(quiz);
      setShuffledOptions(buildShuffledOptionMap(quiz.questions));
    } catch (err) {
      setQuizError(err.message);
    } finally {
      setLoadingQuiz(false);
    }
  }, []);

  useEffect(() => {
    loadQuizzesAndAttempts();
  }, [loadQuizzesAndAttempts]);

  useEffect(() => {
    if (requestedQuizId != null) {
      openQuiz(requestedQuizId);
      onClearRequestedQuiz();
    }
  }, [requestedQuizId, openQuiz, onClearRequestedQuiz]);

  const handleGenerate = async (e) => {
    e.preventDefault();
    const cleaned = topic.trim();
    if (!cleaned || generating) return;
    setGenerating(true);
    setGenMessage({
      kind: "info",
      text: "Finding relevant chunks and generating grounded MCQs via qwen3.5:4b...",
    });
    try {
      const quiz = await apiJson("/api/quizzes/generate", {
        method: "POST",
        body: JSON.stringify({ topic: cleaned, num_questions: numQuestions }),
      });
      setGenMessage({
        kind: "ok",
        text: `Saved "${quiz.title}" (${quiz.question_count} questions) to PostgreSQL.`,
      });
      setTopic("");
      setActiveQuiz(quiz);
      setShuffledOptions(buildShuffledOptionMap(quiz.questions));
      setSelections({});
      setAttemptResult(null);
      await loadQuizzesAndAttempts();
      onRefreshSidebar();
    } catch (err) {
      setGenMessage({ kind: "error", text: err.message });
    } finally {
      setGenerating(false);
    }
  };

  const handleSubmitAttempt = async (e) => {
    e.preventDefault();
    if (!activeQuiz || submitting) return;
    setSubmitting(true);
    setQuizError("");
    try {
      // Selections already store the ORIGINAL option keys (A/B/C/D)
      const result = await apiJson(`/api/quizzes/${activeQuiz.quiz_id}/attempts`, {
        method: "POST",
        body: JSON.stringify({ answers: selections }),
      });
      setAttemptResult(result);
      await loadQuizzesAndAttempts();
      onRefreshSidebar();
    } catch (err) {
      setQuizError(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleRetake = () => {
    if (!activeQuiz) return;
    setAttemptResult(null);
    setSelections({});
    setQuizError("");
    // Re-shuffle display order on every retake while preserving original option keys
    setShuffledOptions(buildShuffledOptionMap(activeQuiz.questions));
  };

  const getOptionText = (questionId, key) => {
    const q = activeQuiz?.questions?.find((item) => item.question_id === questionId);
    return q?.options?.[key] || "";
  };

  return (
    <section className="tab-panel">
      <header className="panel-header">
        <div>
          <h2>Grounded Quizzes &amp; Attempts</h2>
          <p>
            Questions stay grounded in your lecture chunks and are graded
            transactionally into <code>attempts</code> and{" "}
            <code>attempt_answers</code>.
          </p>
        </div>
      </header>

      {listError && (
        <ErrorBanner message={listError} onRetry={loadQuizzesAndAttempts} />
      )}

      <div className="card highlight-card">
        <h3>
          <IconSparkle size={15} /> Generate a New Quiz
        </h3>
        <form className="inline-form" onSubmit={handleGenerate}>
          <input
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="Topic (e.g., Common IC packages, BFS and DFS, Shadow paging)"
            required
          />
          <select
            value={numQuestions}
            onChange={(e) => setNumQuestions(Number(e.target.value))}
          >
            <option value={3}>3 questions</option>
            <option value={5}>5 questions</option>
            <option value={8}>8 questions</option>
          </select>
          <button
            type="submit"
            className="btn-primary"
            disabled={generating || !topic.trim()}
          >
            {generating ? (
              <>
                <span className="spinner sm" aria-hidden="true" />
                Generating...
              </>
            ) : (
              "Generate Quiz"
            )}
          </button>
        </form>
        {genMessage && (
          <p className={`status-line ${genMessage.kind}`}>{genMessage.text}</p>
        )}
      </div>

      <div className="split-grid">
        <div className="card">
          <h3>Saved Quizzes</h3>
          {loadingList ? (
            <LoadingState label="Loading saved quizzes..." />
          ) : quizzes.length ? (
            <div className="list-stack">
              {quizzes.map((q) => (
                <button
                  key={q.quiz_id}
                  type="button"
                  className={`quiz-list-item ${activeQuiz?.quiz_id === q.quiz_id ? "active" : ""}`}
                  onClick={() => openQuiz(q.quiz_id)}
                >
                  <div className="q-title">{q.title}</div>
                  <div className="q-meta">
                    {q.question_count} Qs • {q.attempt_count} attempt(s) •{" "}
                    {fmtDate(q.created_at)}
                  </div>
                </button>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={<IconQuiz size={22} />}
              title="No quizzes yet"
              subtitle="Generate one above or ask in Chat to create a quiz."
            />
          )}
        </div>

        <div className="card">
          <div className="row-between card-head-row">
            <div>
              <h3>{activeQuiz ? activeQuiz.title : "Select or generate a quiz"}</h3>
              {activeQuiz && (
                <span className="muted">
                  {activeQuiz.question_count} questions •{" "}
                  {activeQuiz.course_title || "Course notes"}
                </span>
              )}
            </div>
            {activeQuiz && !attemptResult && (
              <button
                type="button"
                className="ghost-btn sm-btn"
                onClick={() =>
                  setShuffledOptions(buildShuffledOptionMap(activeQuiz.questions))
                }
                title="Shuffle option display order"
              >
                <IconShuffle size={13} /> Shuffle
              </button>
            )}
          </div>

          {quizError && (
            <ErrorBanner message={quizError} onDismiss={() => setQuizError("")} />
          )}

          {loadingQuiz ? (
            <LoadingState label="Loading quiz questions..." />
          ) : !activeQuiz ? (
            <EmptyState
              icon={<IconQuiz size={24} />}
              title="Ready when you are"
              subtitle="Pick a saved quiz on the left or generate a new one above."
            />
          ) : attemptResult ? (
            <div className="attempt-result-view">
              <div
                className={`result-banner ${attemptResult.accuracy_pct >= 70 ? "good" : "warn"}`}
              >
                <div>
                  <strong>Attempt #{attemptResult.attempt_id} saved</strong>
                  <span className="muted"> • Graded against original answer keys</span>
                </div>
                <div className="result-score">
                  {attemptResult.score} / {attemptResult.total_questions} (
                  {attemptResult.accuracy_pct}%)
                </div>
              </div>

              {attemptResult.results.map((r, idx) => (
                <div
                  key={r.question_id}
                  className={`question-card ${r.is_correct ? "correct" : "wrong"}`}
                >
                  <div className="question-title">
                    <span>
                      {idx + 1}. {r.text}
                    </span>
                    <span className={`badge ${r.is_correct ? "ok" : "refused"}`}>
                      {r.is_correct ? "Correct" : "Incorrect"}
                    </span>
                  </div>
                  <div className="answer-summary">
                    <div>
                      Your answer:{" "}
                      <strong>
                        {getOptionText(r.question_id, r.selected_option) ||
                          r.selected_option ||
                          "—"}
                      </strong>{" "}
                      <span className="muted">(key {r.selected_option || "—"})</span>
                    </div>
                    <div>
                      Correct answer:{" "}
                      <strong>
                        {getOptionText(r.question_id, r.correct_option) ||
                          r.correct_option}
                      </strong>{" "}
                      <span className="muted">(key {r.correct_option})</span>
                    </div>
                  </div>
                  {r.source && (
                    <div className="q-source">
                      Source: {r.source.file_name}, page/slide {r.source.page_number}
                    </div>
                  )}
                </div>
              ))}

              <button
                type="button"
                className="btn-primary"
                onClick={handleRetake}
              >
                <IconShuffle size={15} />
                <span>Retake Quiz (Shuffle Options)</span>
              </button>
            </div>
          ) : (
            <form onSubmit={handleSubmitAttempt}>
              {activeQuiz.questions.map((q, idx) => {
                const choices = shuffledOptions[q.question_id] || [];
                return (
                  <div key={q.question_id} className="question-card">
                    <div className="question-title">
                      <span>
                        {idx + 1}. {q.text}
                      </span>
                    </div>
                    <div className="options-list">
                      {choices.map((opt) => {
                        const checked =
                          selections[q.question_id] === opt.originalKey;
                        return (
                          <label
                            key={opt.originalKey}
                            className={`option-label ${checked ? "selected" : ""}`}
                          >
                            <input
                              type="radio"
                              name={`q_${q.question_id}`}
                              value={opt.originalKey}
                              checked={checked}
                              required
                              onChange={() =>
                                setSelections((prev) => ({
                                  ...prev,
                                  [q.question_id]: opt.originalKey,
                                }))
                              }
                            />
                            <span className="opt-key">{opt.displayKey}</span>
                            <span className="opt-text">{opt.text}</span>
                          </label>
                        );
                      })}
                    </div>
                    {q.source && (
                      <div className="q-source">
                        Source: {q.source.file_name}, page/slide{" "}
                        {q.source.page_number}
                      </div>
                    )}
                  </div>
                );
              })}
              <button
                type="submit"
                className="btn-primary"
                disabled={submitting}
              >
                {submitting ? (
                  <>
                    <span className="spinner sm" aria-hidden="true" />
                    Grading...
                  </>
                ) : (
                  <>
                    <IconCheck size={15} />
                    <span>Submit &amp; Grade Attempt</span>
                  </>
                )}
              </button>
            </form>
          )}
        </div>
      </div>

      <div className="card">
        <h3>
          Attempt History (<code>v_quiz_history</code>)
        </h3>
        {loadingList ? (
          <LoadingState label="Loading attempts..." />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Attempt</th>
                  <th>Quiz</th>
                  <th>Course</th>
                  <th>Score</th>
                  <th>Accuracy</th>
                  <th>Taken At</th>
                </tr>
              </thead>
              <tbody>
                {attempts.length ? (
                  attempts.map((a) => (
                    <tr key={a.attempt_id}>
                      <td>#{a.attempt_id}</td>
                      <td>{a.quiz_title}</td>
                      <td>{a.course_title}</td>
                      <td>
                        {a.score} / {a.total_questions}
                      </td>
                      <td>
                        <span
                          className={`badge ${a.accuracy_pct >= 70 ? "ok" : "warn"}`}
                        >
                          {a.accuracy_pct}%
                        </span>
                      </td>
                      <td className="muted">{fmtDate(a.taken_at)}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={6} className="muted">
                      No quiz attempts recorded yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}
