import { useRef, useState } from "react";
import { uploadDocumentStream } from "../lib/api";
import {
  IconBook,
  IconChart,
  IconChat,
  IconFile,
  IconPlus,
  IconQuiz,
  IconTrash,
  IconUpload,
} from "./Icons";
import { ErrorBanner, LoadingState } from "./Feedback";

function formatSessionTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export default function Sidebar({
  activeTab,
  onSelectTab,
  health,
  docs,
  sessions,
  activeSessionId,
  loadingSidebar,
  sidebarError,
  onRetrySidebar,
  onNewChat,
  onOpenSession,
  onDeleteSession,
  deletingSessionId,
  onDeleteDocument,
  deletingDocId,
  onUploadComplete,
}) {
  const fileInputRef = useRef(null);
  const [uploading, setUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState(null); // { kind, text, pct }

  const handleFileChange = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;

    const dotIdx = file.name.lastIndexOf(".");
    const ext = dotIdx >= 0 ? file.name.slice(dotIdx).toLowerCase() : "";
    if (![".pdf", ".pptx"].includes(ext)) {
      setUploadStatus({
        kind: "error",
        text: `Unsupported file "${file.name}". Only .pdf and .pptx files are allowed.`,
        pct: null,
      });
      return;
    }

    setUploading(true);
    setUploadStatus({ kind: "progress", text: `Uploading ${file.name}...`, pct: 8 });

    try {
      await uploadDocumentStream(file, (payload) => {
        if (payload.type === "progress") {
          const pct =
            payload.total > 0
              ? Math.round((payload.done / payload.total) * 100)
              : 15;
          setUploadStatus({ kind: "progress", text: payload.message, pct });
        } else if (payload.type === "skipped") {
          setUploadStatus({ kind: "warn", text: payload.message, pct: null });
        } else if (payload.type === "done") {
          setUploadStatus({ kind: "ok", text: payload.message, pct: 100 });
          onUploadComplete();
        } else if (payload.type === "error") {
          setUploadStatus({ kind: "error", text: payload.message, pct: null });
        }
      });
    } catch (err) {
      setUploadStatus({
        kind: "error",
        text: `Upload failed: ${err.message}`,
        pct: null,
      });
    } finally {
      setUploading(false);
    }
  };

  const navItems = [
    { id: "chat", label: "Chat & RAG", icon: <IconChat /> },
    { id: "quizzes", label: "Quizzes", icon: <IconQuiz /> },
    { id: "analytics", label: "Analytics & ML", icon: <IconChart /> },
  ];

  const counts = health?.counts;

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-mark">
          <IconBook size={18} />
        </div>
        <div className="brand-copy">
          <h1>StudyVault</h1>
          <p>Offline RAG • pgvector + Ollama</p>
        </div>
      </div>

      <nav className="nav" aria-label="Primary navigation">
        {navItems.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`nav-btn ${activeTab === item.id ? "active" : ""}`}
            onClick={() => onSelectTab(item.id)}
          >
            <span className="nav-icon">{item.icon}</span>
            <span>{item.label}</span>
          </button>
        ))}
      </nav>

      {sidebarError && (
        <ErrorBanner message={sidebarError} onRetry={onRetrySidebar} />
      )}

      <section className="sidebar-section">
        <div className="section-label">Knowledge Base</div>
        <div className="stat-grid">
          <div className="stat-card">
            <strong>{counts ? counts.documents : "—"}</strong>
            <span>Docs</span>
          </div>
          <div className="stat-card">
            <strong>{counts ? counts.chunks : "—"}</strong>
            <span>Chunks</span>
          </div>
          <div className="stat-card">
            <strong>{counts ? counts.quizzes : "—"}</strong>
            <span>Quizzes</span>
          </div>
          <div className="stat-card">
            <strong>{counts ? counts.attempts : "—"}</strong>
            <span>Attempts</span>
          </div>
        </div>
      </section>

      <section className="sidebar-section sessions-section">
        <div className="section-label-row">
          <span className="section-label">Chat Sessions</span>
          <button type="button" className="ghost-xs" onClick={onNewChat}>
            <IconPlus size={12} /> New
          </button>
        </div>
        <div className="session-list">
          {loadingSidebar && !sessions.length ? (
            <LoadingState label="Loading sessions..." />
          ) : sessions.length ? (
            sessions.map((s) => (
              <div
                key={s.session_id}
                className={`session-row ${s.session_id === activeSessionId ? "active" : ""}`}
              >
                <button
                  type="button"
                  className={`session-item ${s.session_id === activeSessionId ? "active" : ""}`}
                  onClick={() => onOpenSession(s.session_id)}
                  title={s.first_prompt}
                >
                  <span className="session-text">{s.first_prompt}</span>
                  {s.started_at && (
                    <span className="session-time">{formatSessionTime(s.started_at)}</span>
                  )}
                </button>
                <button
                  type="button"
                  className="item-delete-btn"
                  disabled={deletingSessionId === s.session_id}
                  onClick={() => onDeleteSession(s)}
                  aria-label={`Delete chat session: ${s.first_prompt}`}
                  title="Delete chat session"
                >
                  {deletingSessionId === s.session_id ? (
                    <span className="spinner xs" aria-hidden="true" />
                  ) : (
                    <IconTrash size={13} />
                  )}
                </button>
              </div>
            ))
          ) : (
            <p className="muted small-pad">No saved sessions yet.</p>
          )}
        </div>
      </section>

      <section className="sidebar-section sidebar-footer">
        <div className="section-label-row">
          <span className="section-label">Ingested Notes</span>
          <button
            type="button"
            className="upload-trigger-btn"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            title="Upload PDF or PPTX to notes/ and ingest"
          >
            <IconUpload size={13} />
            <span>{uploading ? "Ingesting..." : "Upload"}</span>
          </button>
        </div>
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.pptx"
          hidden
          onChange={handleFileChange}
        />

        {uploadStatus && (
          <div
            className={`upload-status ${uploadStatus.kind}`}
            role="status"
            aria-live="polite"
          >
            <div className="upload-status-text">{uploadStatus.text}</div>
            {uploadStatus.pct != null && (
              <div className="bar-track">
                <div
                  className="bar-fill upload-fill"
                  style={{ width: `${Math.max(0, Math.min(100, uploadStatus.pct))}%` }}
                />
              </div>
            )}
          </div>
        )}

        <div className="doc-list">
          {loadingSidebar && !docs.length ? (
            <LoadingState label="Loading notes..." />
          ) : docs.length ? (
            docs.map((d) => (
              <div key={d.document_id} className="doc-item">
                <span className={`doc-type-pill ${d.file_type}`}>
                  <IconFile size={12} />
                  {d.file_type.toUpperCase()}
                </span>
                <div className="doc-info">
                  <div className="doc-name" title={d.file_name}>
                    {d.file_name}
                  </div>
                  <div className="doc-meta">
                    {d.chunk_count} chunks • {d.total_pages} pages/slides
                  </div>
                </div>
                <button
                  type="button"
                  className="item-delete-btn"
                  disabled={deletingDocId === d.document_id}
                  onClick={() => onDeleteDocument(d)}
                  aria-label={`Delete document ${d.file_name}`}
                  title={`Delete ${d.file_name}`}
                >
                  {deletingDocId === d.document_id ? (
                    <span className="spinner xs" aria-hidden="true" />
                  ) : (
                    <IconTrash size={13} />
                  )}
                </button>
              </div>
            ))
          ) : (
            <p className="muted small-pad">No documents ingested yet.</p>
          )}
        </div>
      </section>
    </aside>
  );
}
