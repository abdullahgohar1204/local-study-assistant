import { useEffect, useRef, useState } from "react";
import { streamChat } from "../lib/api";
import { renderMarkdown } from "../lib/markdown";
import { isRefusalText, saveMessageMeta } from "../lib/metaCache";
import { IconQuiz, IconSend, IconSparkle } from "./Icons";
import { ErrorBanner, LoadingState } from "./Feedback";

const STARTER_PROMPTS = [
  {
    label: "Explain BFS & DFS",
    prompt: "Explain BFS and DFS from my notes",
    tag: "RAG",
  },
  {
    label: "What is PGA?",
    prompt: "What is PGA and give its full name and common use",
    tag: "Keyword",
  },
  {
    label: "Quiz on Common ICs",
    prompt: "Create a quiz for common IC packages",
    tag: "Quiz",
  },
  {
    label: "Test refusal guard",
    prompt: "What is the capital of Mars?",
    tag: "Guard",
  },
];

function SourcesPanel({ sources }) {
  if (!sources?.length) return null;
  return (
    <details className="sources-box" open>
      <summary>Citations ({sources.length} chunks)</summary>
      <div className="sources-grid">
        {sources.map((s, idx) => (
          <div key={`${s.chunk_id}-${idx}`} className="source-item">
            <div className="source-head">
              <span className="source-file">
                {s.file_name}
                <span className="source-page">p.{s.page_number}</span>
              </span>
              <span className="source-scores">
                {s.distance != null && (
                  <span className="score-pill">dist {s.distance}</span>
                )}
                {s.rrf_score != null && (
                  <span className="score-pill accent">rrf {s.rrf_score}</span>
                )}
              </span>
            </div>
            {s.snippet && <div className="source-snippet">{s.snippet}</div>}
          </div>
        ))}
      </div>
    </details>
  );
}

function MessageBubble({ message, onOpenQuiz }) {
  if (message.sender === "user") {
    return (
      <div className="msg user">
        <div className="msg-user-text">{message.content}</div>
      </div>
    );
  }

  const confidence =
    message.classification?.confidence != null
      ? ` ${Math.round(message.classification.confidence * 100)}%`
      : "";
  const isRefused = Boolean(message.refused || isRefusalText(message.content));

  return (
    <div className={`msg assistant ${message.error ? "is-error" : ""}`}>
      <div className="msg-meta">
        {message.intent && (
          <span className={`badge ${message.intent}`}>
            {message.intent}
            {confidence}
          </span>
        )}
        {message.search_mode && (
          <span className="meta-pill">{message.search_mode} search</span>
        )}
        {isRefused && (
          <span className="badge refused">out of scope</span>
        )}
        {message.streaming && !message.content && (
          <span className="typing-dots" aria-label="Generating response">
            <span />
            <span />
            <span />
          </span>
        )}
      </div>

      {message.content ? (
        <div
          className="msg-content"
          dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content) }}
        />
      ) : message.streaming ? (
        <p className="muted">Searching your notes and composing answer...</p>
      ) : null}

      {!isRefused && message.quiz && (
        <div className="quiz-jump-wrap">
          <button
            type="button"
            className="btn-primary quiz-jump-btn"
            onClick={() => onOpenQuiz(message.quiz.quiz_id)}
          >
            <IconQuiz size={15} />
            <span>
              Take &ldquo;{message.quiz.title}&rdquo; ({message.quiz.question_count} Qs)
            </span>
          </button>
        </div>
      )}

      {!isRefused && !message.quiz && (
        <SourcesPanel sources={message.sources} />
      )}
    </div>
  );
}

export default function ChatTab({
  sessionId,
  messages,
  setMessages,
  loadingSession,
  sessionError,
  onRetrySession,
  onSessionChange,
  onRefreshSidebar,
  onOpenQuiz,
}) {
  const [input, setInput] = useState("");
  const [searchMode, setSearchMode] = useState("hybrid");
  const [overrideIntent, setOverrideIntent] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [chatError, setChatError] = useState("");
  const scrollRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages, loadingSession]);

  const sendMessage = async (rawText) => {
    const message = (rawText ?? input).trim();
    if (!message || streaming) return;

    setChatError("");
    setInput("");
    setStreaming(true);

    const userMsg = {
      id: `u-${Date.now()}`,
      sender: "user",
      content: message,
    };
    const assistantId = `a-${Date.now()}`;
    const placeholder = {
      id: assistantId,
      sender: "assistant",
      content: "",
      sources: [],
      streaming: true,
    };

    setMessages((prev) => [...prev, userMsg, placeholder]);

    const patchAssistant = (updater) => {
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantId ? { ...m, ...updater(m) } : m))
      );
    };

    let capturedMeta = {
      intent: overrideIntent || undefined,
      classification: null,
      search_mode: null,
      refused: false,
      quiz: null,
    };

    try {
      await streamChat(
        {
          message,
          session_id: sessionId,
          search_mode: searchMode,
          override_intent: overrideIntent || null,
          num_questions: 5,
        },
        (payload) => {
          if (payload.type === "meta") {
            capturedMeta = {
              ...capturedMeta,
              intent: payload.intent,
              classification: payload.classification || null,
              search_mode: payload.search_mode || null,
            };
            patchAssistant(() => ({
              intent: payload.intent,
              classification: payload.classification || null,
              search_mode: payload.search_mode || null,
              sources: [],
            }));
          } else if (payload.type === "token") {
            patchAssistant((curr) => {
              const nextContent = (curr.content || "") + (payload.text || "");
              const refused = Boolean(curr.refused || isRefusalText(nextContent));
              return {
                content: nextContent,
                refused,
                sources: refused ? [] : curr.sources,
                quiz: refused ? null : curr.quiz,
              };
            });
          } else if (payload.type === "error") {
            const detail = payload.detail || "Something went wrong.";
            setChatError(detail);
            patchAssistant(() => ({
              content: `Error: ${detail}`,
              sources: [],
              quiz: null,
              streaming: false,
              error: true,
            }));
          } else if (payload.type === "done") {
            if (payload.session_id) {
              onSessionChange(payload.session_id);
            }
            patchAssistant((curr) => {
              const refused = Boolean(
                payload.refused || curr.refused || isRefusalText(curr.content)
              );
              const finalQuiz = refused ? null : payload.quiz || null;
              const finalIntent = payload.intent || capturedMeta.intent;
              const finalSources = refused ? [] : payload.sources || [];

              if (payload.message_id != null) {
                saveMessageMeta(payload.message_id, {
                  intent: finalIntent,
                  classification: capturedMeta.classification,
                  search_mode: capturedMeta.search_mode,
                  refused,
                  quiz: finalQuiz,
                });
              }

              return {
                id: payload.message_id ?? assistantId,
                message_id: payload.message_id,
                intent: finalIntent,
                refused,
                quiz: finalQuiz,
                sources: finalSources,
                streaming: false,
              };
            });
            onRefreshSidebar();
          }
        }
      );

      // Ensure streaming flag is cleared even if stream ended abruptly without `done`
      patchAssistant((curr) => (curr.streaming ? { streaming: false } : {}));
    } catch (err) {
      setChatError(err.message);
      patchAssistant((curr) => ({
        content: curr.content || `Request failed: ${err.message}`,
        streaming: false,
        error: true,
      }));
    } finally {
      setStreaming(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    sendMessage();
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  return (
    <section className="tab-panel chat-panel">
      <header className="panel-header">
        <div>
          <h2>Intent-Routed Study Chat</h2>
          <p>
            Automatically routes each message to{" "}
            <strong>RAG Q&amp;A</strong>, <strong>Quiz Generator</strong>, or{" "}
            <strong>General Chat</strong>.
          </p>
        </div>
        <div className="controls">
          <label className="select-wrap" title="Retrieval mode for RAG questions">
            <span>Search</span>
            <select
              value={searchMode}
              onChange={(e) => setSearchMode(e.target.value)}
            >
              <option value="hybrid">Hybrid (RRF: Vector + FTS)</option>
              <option value="vector">Vector Only (HNSW)</option>
            </select>
          </label>
          <label
            className="select-wrap"
            title="Let the TF-IDF classifier route automatically, or override"
          >
            <span>Intent</span>
            <select
              value={overrideIntent}
              onChange={(e) => setOverrideIntent(e.target.value)}
            >
              <option value="">Auto (Classifier)</option>
              <option value="question">Force: question</option>
              <option value="quiz">Force: quiz</option>
              <option value="chat">Force: chat</option>
            </select>
          </label>
        </div>
      </header>

      {sessionError && (
        <ErrorBanner message={sessionError} onRetry={onRetrySession} />
      )}
      {chatError && (
        <ErrorBanner message={chatError} onDismiss={() => setChatError("")} />
      )}

      <div ref={scrollRef} className="chat-messages">
        {loadingSession ? (
          <LoadingState label="Restoring conversation history..." />
        ) : messages.length === 0 ? (
          <div className="welcome-card">
            <div className="welcome-badge">
              <IconSparkle size={14} />
              <span>100% Local • Private • Grounded</span>
            </div>
            <h3>Ask anything from your ingested notes</h3>
            <p>
              Answers cite exact lecture files and slide/page numbers. Out-of-scope
              questions are refused cleanly without fake citations.
            </p>
            <div className="prompt-chips">
              {STARTER_PROMPTS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  className="chip"
                  onClick={() => {
                    setInput(item.prompt);
                    inputRef.current?.focus();
                  }}
                >
                  <span className="chip-tag">{item.tag}</span>
                  <span>{item.label}</span>
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg, idx) => (
            <MessageBubble
              key={msg.id ?? msg.message_id ?? idx}
              message={msg}
              onOpenQuiz={onOpenQuiz}
            />
          ))
        )}
      </div>

      <form className="composer" onSubmit={handleSubmit}>
        <textarea
          ref={inputRef}
          rows={2}
          value={input}
          disabled={streaming}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask about your notes, request a quiz, or say hello... (Enter to send, Shift+Enter for newline)"
        />
        <button
          type="submit"
          className="btn-primary send-btn"
          disabled={streaming || !input.trim()}
        >
          {streaming ? (
            <span className="spinner sm" aria-hidden="true" />
          ) : (
            <IconSend size={15} />
          )}
          <span>{streaming ? "Working" : "Send"}</span>
        </button>
      </form>
    </section>
  );
}
