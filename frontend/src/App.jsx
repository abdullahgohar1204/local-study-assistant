import { useCallback, useEffect, useState } from "react";
import { apiJson } from "./lib/api";
import { pruneMessageMeta, resolveReloadedMessageMeta } from "./lib/metaCache";
import Sidebar from "./components/Sidebar";
import ChatTab from "./components/ChatTab";
import QuizzesTab from "./components/QuizzesTab";
import AnalyticsTab from "./components/AnalyticsTab";

export default function App() {
  const [activeTab, setActiveTab] = useState("chat");
  const [health, setHealth] = useState(null);
  const [docs, setDocs] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [loadingSidebar, setLoadingSidebar] = useState(true);
  const [sidebarError, setSidebarError] = useState("");

  const [sessionId, setSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loadingSession, setLoadingSession] = useState(false);
  const [sessionError, setSessionError] = useState("");

  const [requestedQuizId, setRequestedQuizId] = useState(null);
  const [deletingSessionId, setDeletingSessionId] = useState(null);
  const [deletingDocId, setDeletingDocId] = useState(null);

  const loadSidebarData = useCallback(async () => {
    setLoadingSidebar(true);
    setSidebarError("");
    try {
      const [h, d, s] = await Promise.all([
        apiJson("/api/health"),
        apiJson("/api/documents"),
        apiJson("/api/sessions"),
      ]);
      setHealth(h);
      setDocs(d);
      setSessions(s);
    } catch (err) {
      setSidebarError(`Could not load sidebar data: ${err.message}`);
    } finally {
      setLoadingSidebar(false);
    }
  }, []);

  useEffect(() => {
    loadSidebarData();
  }, [loadSidebarData]);

  const openSession = useCallback(
    async (sid) => {
      setActiveTab("chat");
      setSessionId(sid);
      setLoadingSession(true);
      setSessionError("");
      try {
        const rows = await apiJson(`/api/sessions/${sid}/messages`);
        const hydrated = rows.map((m) => {
          const meta = resolveReloadedMessageMeta(m);
          return {
            id: m.message_id,
            message_id: m.message_id,
            sender: m.sender,
            content: m.content,
            created_at: m.created_at,
            ...meta,
          };
        });
        setMessages(hydrated);
        loadSidebarData();
      } catch (err) {
        setSessionError(`Failed to load chat session: ${err.message}`);
      } finally {
        setLoadingSession(false);
      }
    },
    [loadSidebarData]
  );

  const handleNewChat = () => {
    setActiveTab("chat");
    setSessionId(null);
    setMessages([]);
    setSessionError("");
  };

  const handleDeleteSession = useCallback(
    async (session) => {
      const ok = window.confirm(
        `Delete chat session "${session.first_prompt}" and all of its messages?`
      );
      if (!ok) return;

      setDeletingSessionId(session.session_id);
      setSidebarError("");
      try {
        const res = await apiJson(`/api/sessions/${session.session_id}`, {
          method: "DELETE",
        });
        pruneMessageMeta(res.message_ids || []);
        if (sessionId === session.session_id) {
          setSessionId(null);
          setMessages([]);
          setSessionError("");
        }
        await loadSidebarData();
      } catch (err) {
        setSidebarError(`Failed to delete chat session "${session.first_prompt}": ${err.message}`);
      } finally {
        setDeletingSessionId(null);
      }
    },
    [loadSidebarData, sessionId]
  );

  const handleDeleteDocument = useCallback(
    async (doc) => {
      const ok = window.confirm(
        `Delete "${doc.file_name}" (${doc.chunk_count} chunks) from the database and notes/?`
      );
      if (!ok) return;

      setDeletingDocId(doc.document_id);
      setSidebarError("");
      try {
        await apiJson(`/api/documents/${doc.document_id}`, {
          method: "DELETE",
        });
        await loadSidebarData();
      } catch (err) {
        setSidebarError(`Failed to delete "${doc.file_name}": ${err.message}`);
      } finally {
        setDeletingDocId(null);
      }
    },
    [loadSidebarData]
  );

  const handleOpenQuizFromChat = (quizId) => {
    setRequestedQuizId(quizId);
    setActiveTab("quizzes");
  };

  return (
    <div className="app-shell">
      <Sidebar
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        health={health}
        docs={docs}
        sessions={sessions}
        activeSessionId={sessionId}
        loadingSidebar={loadingSidebar}
        sidebarError={sidebarError}
        onRetrySidebar={loadSidebarData}
        onNewChat={handleNewChat}
        onOpenSession={openSession}
        onDeleteSession={handleDeleteSession}
        deletingSessionId={deletingSessionId}
        onDeleteDocument={handleDeleteDocument}
        deletingDocId={deletingDocId}
        onUploadComplete={loadSidebarData}
      />

      <main className="main">
        <div className={activeTab === "chat" ? "tab-wrap active" : "tab-wrap"}>
          <ChatTab
            sessionId={sessionId}
            messages={messages}
            setMessages={setMessages}
            loadingSession={loadingSession}
            sessionError={sessionError}
            onRetrySession={() => sessionId != null && openSession(sessionId)}
            onSessionChange={setSessionId}
            onRefreshSidebar={loadSidebarData}
            onOpenQuiz={handleOpenQuizFromChat}
          />
        </div>

        <div className={activeTab === "quizzes" ? "tab-wrap active" : "tab-wrap"}>
          {activeTab === "quizzes" && (
            <QuizzesTab
              requestedQuizId={requestedQuizId}
              onClearRequestedQuiz={() => setRequestedQuizId(null)}
              onRefreshSidebar={loadSidebarData}
            />
          )}
        </div>

        <div className={activeTab === "analytics" ? "tab-wrap active" : "tab-wrap"}>
          {activeTab === "analytics" && (
            <AnalyticsTab
              intentMetrics={health?.intent_metrics || null}
              onRefreshHealth={loadSidebarData}
            />
          )}
        </div>
      </main>
    </div>
  );
}
