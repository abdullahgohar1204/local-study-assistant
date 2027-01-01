const state = {
  sessionId: null,
  activeQuizId: null,
  streaming: false,
  intentMetrics: null,
};

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function fmtDate(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString();
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json();
}

function switchTab(tab) {
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tab}`);
  });
  if (tab === "quizzes") {
    loadQuizzes();
    loadAttempts();
  } else if (tab === "analytics") {
    loadTopicAnalytics();
    renderIntentMetrics();
  }
}

async function loadHealthAndSidebar() {
  const [health, docs, sessions] = await Promise.all([
    api("/api/health"),
    api("/api/documents"),
    api("/api/sessions"),
  ]);

  document.getElementById("stat-docs").textContent = health.counts.documents;
  document.getElementById("stat-chunks").textContent = health.counts.chunks;
  document.getElementById("stat-quizzes").textContent = health.counts.quizzes;
  document.getElementById("stat-attempts").textContent = health.counts.attempts;
  state.intentMetrics = health.intent_metrics;

  const docList = document.getElementById("doc-list");
  docList.innerHTML = docs.length
    ? docs
        .map(
          (d) => `
          <div class="doc-item">
            <div class="doc-name">${esc(d.file_name)}</div>
            <div class="doc-meta">${d.chunk_count} chunks • ${d.total_pages} slides/pages</div>
          </div>`
        )
        .join("")
    : `<p class="muted">No documents ingested yet.</p>`;

  const sessionList = document.getElementById("session-list");
  sessionList.innerHTML = sessions.length
    ? sessions
        .map(
          (s) => `
          <button class="session-item ${s.session_id === state.sessionId ? "active" : ""}" data-sid="${s.session_id}" title="${esc(s.first_prompt)}">
            #${s.session_id}: ${esc(s.first_prompt)}
          </button>`
        )
        .join("")
    : `<p class="muted">No sessions yet.</p>`;

  sessionList.querySelectorAll(".session-item").forEach((btn) => {
    btn.addEventListener("click", () => openSession(Number(btn.dataset.sid)));
  });

  renderIntentMetrics();
}

function renderSourcesHtml(sources) {
  if (!sources || !sources.length) return "";
  const items = sources
    .map((s) => {
      const scoreParts = [];
      if (s.distance != null) scoreParts.push(`dist: ${s.distance}`);
      if (s.rrf_score != null) scoreParts.push(`rrf: ${s.rrf_score}`);
      return `
        <div class="source-item">
          <div class="source-head">
            <span>${esc(s.file_name)} — page/slide ${s.page_number}</span>
            <span class="muted">${scoreParts.join(" • ")}</span>
          </div>
          <div class="source-snippet">${esc(s.snippet || "")}</div>
        </div>`;
    })
    .join("");
  return `
    <details class="sources-box" open>
      <summary>Citations (${sources.length} chunks)</summary>
      ${items}
    </details>`;
}

function clearWelcome() {
  const w = document.querySelector(".welcome-card");
  if (w) w.remove();
}

function renderQuizButtonHtml(quiz) {
  if (!quiz || !quiz.quiz_id) return "";
  return `
    <div style="margin-top: 10px;">
      <button class="btn-primary open-gen-quiz-btn" type="button" data-qid="${quiz.quiz_id}">
        Take "${esc(quiz.title)}" (${quiz.question_count} Qs)
      </button>
    </div>`;
}

function wireQuizButtons(container) {
  container.querySelectorAll(".open-gen-quiz-btn").forEach((btn) => {
    if (btn.dataset.wired) return;
    btn.dataset.wired = "1";
    btn.addEventListener("click", () => {
      switchTab("quizzes");
      openQuiz(Number(btn.dataset.qid));
    });
  });
}

function formatLatex(expr) {
  let s = expr.trim();
  s = s
    .replaceAll("\\cdot", " · ")
    .replaceAll("\\times", " × ")
    .replaceAll("\\leq", " ≤ ")
    .replaceAll("\\le", " ≤ ")
    .replaceAll("\\geq", " ≥ ")
    .replaceAll("\\ge", " ≥ ")
    .replaceAll("\\neq", " ≠ ")
    .replaceAll("\\ne", " ≠ ")
    .replaceAll("\\ll", " ≪ ")
    .replaceAll("\\gg", " ≫ ")
    .replaceAll("\\approx", " ≈ ")
    .replaceAll("\\infty", "∞")
    .replaceAll("\\rightarrow", " → ")
    .replaceAll("\\to", " → ")
    .replaceAll("\\leftarrow", " ← ")
    .replaceAll("\\leftrightarrow", " ↔ ")
    .replaceAll("\\pm", "±")
    .replaceAll("\\alpha", "α")
    .replaceAll("\\beta", "β")
    .replaceAll("\\theta", "θ")
    .replaceAll("\\Theta", "Θ")
    .replaceAll("\\Omega", "Ω")
    .replaceAll("\\log", "log")
    .replaceAll("\\min", "min")
    .replaceAll("\\max", "max")
    .replace(/\\text\{([^}]*)\}/g, "$1")
    .replace(/\\mathrm\{([^}]*)\}/g, "$1")
    .replace(/\\mathbf\{([^}]*)\}/g, "<strong>$1</strong>")
    .replace(/\\sqrt\{([^}]*)\}/g, "√($1)")
    .replace(/\\frac\{([^}]*)\}\{([^}]*)\}/g, "($1)/($2)")
    .replace(/\^\{([^}]+)\}/g, "<sup>$1</sup>")
    .replace(/\^([A-Za-z0-9+\-]+)/g, "<sup>$1</sup>")
    .replace(/_\{([^}]+)\}/g, "<sub>$1</sub>")
    .replace(/_([A-Za-z0-9+\-]+)/g, "<sub>$1</sub>")
    .replace(/\s+/g, " ")
    .trim();
  return `<span class="math-inline">${s}</span>`;
}

function formatInline(text) {
  const stash = [];
  const keep = (html) => {
    const key = `\u0000${stash.length}\u0000`;
    stash.push(html);
    return key;
  };

  // Preserve inline code before touching bold/italic/math
  let s = text.replace(/`([^`\n]+)`/g, (_, code) => keep(`<code>${code}</code>`));

  // Display/inline LaTeX math (skip plain currency like "$10 and $20")
  s = s.replace(/\$\$([\s\S]+?)\$\$/g, (_, m) => keep(formatLatex(m)));
  s = s.replace(/\\\[([\s\S]+?)\\\]/g, (_, m) => keep(formatLatex(m)));
  s = s.replace(/\\\((.+?)\\\)/g, (_, m) => keep(formatLatex(m)));
  s = s.replace(/\$([^\s$](?:[^$\n]*?[^\s$])?)\$/g, (full, m) => {
    if (/^\d+(?:[.,]\d+)?(?:\s+(?:and|or|to)\s+\d+(?:[.,]\d+)?)?$/i.test(m.trim())) {
      return full;
    }
    return keep(formatLatex(m));
  });

  // Bold / italic markdown
  s = s.replace(/\*\*\*([^*\n]+?)\*\*\*/g, "<strong><em>$1</em></strong>");
  s = s.replace(/\*\*([^*\n]+?)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/__([^_\n]+?)__/g, "<strong>$1</strong>");
  s = s.replace(/(^|[\s(])\*([^*\n]+?)\*(?=$|[\s.,;:!?)])/g, "$1<em>$2</em>");

  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => stash[Number(i)]);
}

function renderMarkdown(raw) {
  if (!raw) return "";
  const escaped = esc(raw).replace(/\r\n/g, "\n");
  const blocks = [];
  const withStashedCode = escaped.replace(/```[^\n]*\n?([\s\S]*?)```/g, (_, code) => {
    const idx = blocks.length;
    blocks.push(`<pre class="md-pre"><code>${code.replace(/\n$/, "")}</code></pre>`);
    return `\n\u0001BLOCK${idx}\u0001\n`;
  });

  const lines = withStashedCode.split("\n");
  const out = [];
  let listType = null;
  let para = [];

  const flushPara = () => {
    if (!para.length) return;
    out.push(`<p>${para.map(formatInline).join("<br />")}</p>`);
    para = [];
  };
  const closeList = () => {
    if (!listType) return;
    out.push(`</${listType}>`);
    listType = null;
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      flushPara();
      closeList();
      continue;
    }

    const blockMatch = line.match(/^\u0001BLOCK(\d+)\u0001$/);
    if (blockMatch) {
      flushPara();
      closeList();
      out.push(blocks[Number(blockMatch[1])]);
      continue;
    }

    if (/^(-{3,}|\*{3,})$/.test(line)) {
      flushPara();
      closeList();
      out.push('<hr class="md-hr" />');
      continue;
    }

    const headingMatch = line.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      flushPara();
      closeList();
      out.push(`<h4 class="md-h">${formatInline(headingMatch[2])}</h4>`);
      continue;
    }

    const ulMatch = line.match(/^[*\-•]\s+(.+)$/);
    if (ulMatch) {
      flushPara();
      if (listType !== "ul") {
        closeList();
        out.push("<ul>");
        listType = "ul";
      }
      out.push(`<li>${formatInline(ulMatch[1])}</li>`);
      continue;
    }

    const olMatch = line.match(/^\d+[.)]\s+(.+)$/);
    if (olMatch) {
      flushPara();
      if (listType !== "ol") {
        closeList();
        out.push("<ol>");
        listType = "ol";
      }
      out.push(`<li>${formatInline(olMatch[1])}</li>`);
      continue;
    }

    closeList();
    para.push(line);
  }

  flushPara();
  closeList();
  return out.join("");
}

function appendMessage(role, content, meta = {}) {
  clearWelcome();
  const container = document.getElementById("chat-messages");
  const el = document.createElement("div");
  el.className = `msg ${role}`;

  if (role === "user") {
    el.textContent = content;
  } else {
    const badges = [];
    if (meta.intent) {
      const conf =
        meta.classification?.confidence != null
          ? ` ${(meta.classification.confidence * 100).toFixed(0)}%`
          : "";
      badges.push(`<span class="badge ${esc(meta.intent)}">${esc(meta.intent)}${conf}</span>`);
    }
    if (meta.search_mode) {
      badges.push(`<span class="muted">${esc(meta.search_mode)} search</span>`);
    }
    if (meta.refused) {
      badges.push(`<span class="badge refused">out of scope</span>`);
    }

    const extraHtml = [
      renderSourcesHtml(meta.sources),
      renderQuizButtonHtml(meta.quiz),
    ].join("");

    el.innerHTML = `
      <div class="msg-meta">${badges.join("")}</div>
      <div class="msg-content">${renderMarkdown(content)}</div>
      <div class="msg-extra">${extraHtml}</div>`;
    wireQuizButtons(el);
  }

  container.appendChild(el);
  container.scrollTop = container.scrollHeight;
  return el;
}

async function openSession(sessionId) {
  state.sessionId = sessionId;
  switchTab("chat");
  const msgs = await api(`/api/sessions/${sessionId}/messages`);
  const container = document.getElementById("chat-messages");
  container.innerHTML = "";
  msgs.forEach((m) => {
    appendMessage(m.sender, m.content, {
      sources: m.refused ? [] : m.sources,
      intent: m.intent || (m.sender === "assistant" && m.sources.length ? "question" : m.sender === "assistant" ? "chat" : undefined),
      quiz: m.quiz || null,
      refused: Boolean(m.refused),
    });
  });
  loadHealthAndSidebar();
}

function startNewChat() {
  state.sessionId = null;
  const container = document.getElementById("chat-messages");
  container.innerHTML = `
    <div class="welcome-card">
      <h3>New Study Session</h3>
      <p>Ask a question about your notes, request a quiz, or chat naturally.</p>
      <div class="prompt-chips">
        <button class="chip" data-prompt="Explain BFS and DFS from my notes">Explain BFS and DFS</button>
        <button class="chip" data-prompt="What does my ADBMS Week 8 lecture cover?">ADBMS Week 8 summary</button>
        <button class="chip" data-prompt="Give me 3 MCQs on BFS and DFS">Generate 3 MCQs on BFS/DFS</button>
        <button class="chip" data-prompt="What is the capital of Mars?">Test out-of-scope refusal</button>
      </div>
    </div>`;
  wirePromptChips();
  loadHealthAndSidebar();
}

async function handleChatSubmit(event) {
  event.preventDefault();
  if (state.streaming) return;

  const input = document.getElementById("chat-input");
  const sendBtn = document.getElementById("send-btn");
  const message = input.value.trim();
  if (!message) return;

  const searchMode = document.getElementById("search-mode").value;
  const overrideIntent = document.getElementById("intent-override").value || null;

  input.value = "";
  appendMessage("user", message);
  const assistantEl = appendMessage("assistant", "Thinking...", {});
  const metaEl = assistantEl.querySelector(".msg-meta");
  const contentEl = assistantEl.querySelector(".msg-content");
  const extraEl = assistantEl.querySelector(".msg-extra");
  const container = document.getElementById("chat-messages");

  state.streaming = true;
  sendBtn.disabled = true;

  try {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message,
        session_id: state.sessionId,
        search_mode: searchMode,
        override_intent: overrideIntent,
        num_questions: 5,
      }),
    });
    if (!res.ok) {
      throw new Error(await res.text());
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let fullText = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";

      for (const frame of frames) {
        if (!frame.startsWith("data: ")) continue;
        const payload = JSON.parse(frame.slice(6));

        if (payload.type === "meta") {
          const conf =
            payload.classification?.confidence != null
              ? ` ${(payload.classification.confidence * 100).toFixed(0)}%`
              : "";
          const parts = [
            `<span class="badge ${esc(payload.intent)}">${esc(payload.intent)}${conf}</span>`,
          ];
          if (payload.search_mode) {
            parts.push(`<span class="muted">${esc(payload.search_mode)} search</span>`);
          }
          metaEl.innerHTML = parts.join("");
          extraEl.innerHTML = renderSourcesHtml(payload.sources);
        } else if (payload.type === "token") {
          fullText += payload.text;
          contentEl.innerHTML = renderMarkdown(fullText);
          container.scrollTop = container.scrollHeight;
        } else if (payload.type === "error") {
          contentEl.textContent = `Error: ${payload.detail}`;
        } else if (payload.type === "done") {
          if (payload.session_id) state.sessionId = payload.session_id;
          if (fullText) {
            contentEl.innerHTML = renderMarkdown(fullText);
          }
          if (payload.refused) {
            metaEl.insertAdjacentHTML("beforeend", `<span class="badge refused">out of scope</span>`);
            extraEl.innerHTML = "";
          } else if (payload.quiz) {
            extraEl.innerHTML = renderQuizButtonHtml(payload.quiz);
            wireQuizButtons(extraEl);
          } else {
            extraEl.innerHTML = renderSourcesHtml(payload.sources);
          }
          loadHealthAndSidebar();
        }
      }
    }
  } catch (err) {
    contentEl.textContent = `Request failed: ${err.message}`;
  } finally {
    state.streaming = false;
    sendBtn.disabled = false;
  }
}

async function loadQuizzes() {
  const quizzes = await api("/api/quizzes");
  const list = document.getElementById("quiz-list");
  list.innerHTML = quizzes.length
    ? quizzes
        .map(
          (q) => `
          <button class="quiz-list-item ${q.quiz_id === state.activeQuizId ? "active" : ""}" data-qid="${q.quiz_id}">
            <div class="q-title">${esc(q.title)}</div>
            <div class="q-meta">${q.question_count} Qs • ${q.attempt_count} attempt(s) • ${fmtDate(q.created_at)}</div>
          </button>`
        )
        .join("")
    : `<p class="muted">No quizzes saved yet. Generate your first quiz above!</p>`;

  list.querySelectorAll(".quiz-list-item").forEach((btn) => {
    btn.addEventListener("click", () => openQuiz(Number(btn.dataset.qid)));
  });
}

async function openQuiz(quizId) {
  state.activeQuizId = quizId;
  const quiz = await api(`/api/quizzes/${quizId}`);
  document.getElementById("active-quiz-title").textContent = quiz.title;
  document.getElementById("active-quiz-meta").textContent = `${quiz.question_count} questions • ${quiz.course_title}`;

  const body = document.getElementById("active-quiz-body");
  body.innerHTML = `
    <form id="quiz-attempt-form">
      ${quiz.questions
        .map(
          (q, idx) => `
          <div class="question-card" data-qid="${q.question_id}">
            <div class="question-title">${idx + 1}. ${esc(q.text)}</div>
            ${Object.entries(q.options)
              .map(
                ([key, val]) => `
                <label class="option-label">
                  <input type="radio" name="q_${q.question_id}" value="${esc(key)}" required />
                  <span><strong>${esc(key)}.</strong> ${esc(val)}</span>
                </label>`
              )
              .join("")}
            ${
              q.source
                ? `<div class="muted" style="margin-top:6px;">Source: ${esc(q.source.file_name)}, page/slide ${q.source.page_number}</div>`
                : ""
            }
          </div>`
        )
        .join("")}
      <button type="submit" class="btn-primary">Submit &amp; Grade Attempt</button>
    </form>`;

  document.getElementById("quiz-attempt-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const answers = {};
    quiz.questions.forEach((q) => {
      const checked = body.querySelector(`input[name="q_${q.question_id}"]:checked`);
      if (checked) answers[q.question_id] = checked.value;
    });
    const result = await api(`/api/quizzes/${quizId}/attempts`, {
      method: "POST",
      body: JSON.stringify({ answers }),
    });
    renderAttemptResult(result);
    loadQuizzes();
    loadAttempts();
    loadHealthAndSidebar();
  });

  loadQuizzes();
}

function renderAttemptResult(result) {
  const body = document.getElementById("active-quiz-body");
  body.innerHTML = `
    <div class="result-banner">
      Attempt #${result.attempt_id} saved! Score: ${result.score} / ${result.total_questions} (${result.accuracy_pct}%)
    </div>
    ${result.results
      .map(
        (r, idx) => `
        <div class="question-card ${r.is_correct ? "correct" : "wrong"}">
          <div class="question-title">
            ${idx + 1}. ${esc(r.text)}
            <span class="badge ${r.is_correct ? "ok" : "refused"}" style="margin-left:8px;">
              ${r.is_correct ? "Correct" : "Incorrect"}
            </span>
          </div>
          <div>Your answer: <strong>${esc(r.selected_option || "—")}</strong> • Correct answer: <strong>${esc(r.correct_option)}</strong></div>
          ${
            r.source
              ? `<div class="muted" style="margin-top:4px;">Source: ${esc(r.source.file_name)}, page/slide ${r.source.page_number}</div>`
              : ""
          }
        </div>`
      )
      .join("")}
    <button class="ghost-btn" id="retake-quiz-btn">Retake Quiz</button>`;

  document.getElementById("retake-quiz-btn").addEventListener("click", () => openQuiz(result.quiz_id));
}

async function handleQuizGenerate(event) {
  event.preventDefault();
  const topicInput = document.getElementById("quiz-topic");
  const count = Number(document.getElementById("quiz-count").value);
  const btn = document.getElementById("quiz-gen-btn");
  const status = document.getElementById("quiz-gen-status");
  const topic = topicInput.value.trim();
  if (!topic) return;

  btn.disabled = true;
  status.textContent = "Retrieving course chunks and generating grounded MCQs via qwen3.5:4b...";
  try {
    const quiz = await api("/api/quizzes/generate", {
      method: "POST",
      body: JSON.stringify({ topic, num_questions: count }),
    });
    status.textContent = `Saved "${quiz.title}" (${quiz.question_count} questions) to PostgreSQL.`;
    topicInput.value = "";
    await openQuiz(quiz.quiz_id);
    loadHealthAndSidebar();
  } catch (err) {
    status.textContent = `Error: ${err.message}`;
  } finally {
    btn.disabled = false;
  }
}

async function loadAttempts() {
  const attempts = await api("/api/attempts");
  const tbody = document.getElementById("attempts-table-body");
  tbody.innerHTML = attempts.length
    ? attempts
        .map(
          (a) => `
          <tr>
            <td>#${a.attempt_id}</td>
            <td>${esc(a.quiz_title)}</td>
            <td>${esc(a.course_title)}</td>
            <td>${a.score} / ${a.total_questions}</td>
            <td>${a.accuracy_pct}%</td>
            <td>${fmtDate(a.taken_at)}</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="6" class="muted">No quiz attempts recorded yet.</td></tr>`;
}

async function loadTopicAnalytics() {
  const rows = await api("/api/analytics/topics");
  const el = document.getElementById("topic-analytics-body");
  el.innerHTML = rows.length
    ? rows
        .map(
          (r) => `
          <div class="topic-bar-row">
            <div class="topic-bar-head">
              <strong>${esc(r.topic_name)}</strong>
              <span>
                ${r.correct_count}/${r.total_answered} (${r.accuracy_pct}%)
                ${r.needs_revision ? `<span class="badge warn">Needs Revision</span>` : `<span class="badge ok">Strong</span>`}
              </span>
            </div>
            <div class="bar-track">
              <div class="bar-fill ${r.needs_revision ? "weak" : ""}" style="width: ${Math.min(100, r.accuracy_pct)}%"></div>
            </div>
          </div>`
        )
        .join("")
    : `<p class="muted">Take a quiz to populate per-topic accuracy analytics.</p>`;
}

function renderIntentMetrics() {
  const el = document.getElementById("intent-metrics-body");
  const m = state.intentMetrics;
  if (!m) {
    el.innerHTML = `<p class="muted">Run <code>train_intent.py</code> to generate intent metrics.</p>`;
    return;
  }
  const labels = m.labels || [];
  const cm = m.confusion_matrix || [];
  el.innerHTML = `
    <p><strong>Model:</strong> ${esc(m.model)}</p>
    <p><strong>Dataset:</strong> ${m.total_valid_samples} valid samples (${Object.entries(m.label_distribution || {}).map(([k, v]) => `${k}: ${v}`).join(", ")})</p>
    <p><strong>Hold-out Test Accuracy:</strong> <span class="badge ok">${(m.test_accuracy * 100).toFixed(2)}%</span>
       &nbsp; <strong>5-Fold CV:</strong> ${(m.cv_5fold_mean * 100).toFixed(2)}% ± ${(m.cv_5fold_std * 100).toFixed(2)}%</p>
    <table class="cm-table">
      <thead>
        <tr>
          <th>Actual \\ Pred</th>
          ${labels.map((l) => `<th>${esc(l)}</th>`).join("")}
        </tr>
      </thead>
      <tbody>
        ${cm
          .map(
            (row, i) => `
            <tr>
              <th>${esc(labels[i])}</th>
              ${row.map((val, j) => `<td class="${i === j ? "cm-diag" : ""}">${val}</td>`).join("")}
            </tr>`
          )
          .join("")}
      </tbody>
    </table>`;
}

function wirePromptChips() {
  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.getElementById("chat-input").value = chip.dataset.prompt;
      document.getElementById("chat-input").focus();
    });
  });
}

function setUploadStatus(text, kind = "", pct = null) {
  const box = document.getElementById("upload-status");
  const label = document.getElementById("upload-status-text");
  const track = document.getElementById("upload-progress-track");
  const fill = document.getElementById("upload-progress-fill");

  box.className = `upload-status${kind ? ` ${kind}` : ""}`;
  label.textContent = text;
  if (pct == null) {
    track.classList.add("hidden");
  } else {
    track.classList.remove("hidden");
    fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
  }
}

async function handleFileUpload(event) {
  const input = event.target;
  const file = input.files?.[0];
  if (!file) return;

  const btn = document.getElementById("upload-notes-btn");
  const ext = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
  if (![".pdf", ".pptx"].includes(ext)) {
    setUploadStatus(`Unsupported file "${file.name}". Only .pdf and .pptx are allowed.`, "error");
    input.value = "";
    return;
  }

  btn.disabled = true;
  setUploadStatus(`Uploading ${file.name}...`, "", 5);

  try {
    const res = await fetch("/api/documents/upload", {
      method: "POST",
      headers: {
        "X-Filename": encodeURIComponent(file.name),
        "Content-Type": "application/octet-stream",
      },
      body: file,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const data = await res.json();
        detail = data.detail || detail;
      } catch {}
      throw new Error(detail);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";

      for (const frame of frames) {
        if (!frame.startsWith("data: ")) continue;
        const payload = JSON.parse(frame.slice(6));
        if (payload.type === "progress") {
          const pct = payload.total > 0 ? Math.round((payload.done / payload.total) * 100) : 10;
          setUploadStatus(payload.message, "", pct);
        } else if (payload.type === "skipped") {
          setUploadStatus(payload.message, "warn", null);
        } else if (payload.type === "done") {
          setUploadStatus(payload.message, "ok", 100);
          await loadHealthAndSidebar();
        } else if (payload.type === "error") {
          setUploadStatus(payload.message, "error", null);
        }
      }
    }
  } catch (err) {
    setUploadStatus(`Upload failed: ${err.message}`, "error", null);
  } finally {
    btn.disabled = false;
    input.value = "";
  }
}

function init() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.getElementById("new-chat-btn").addEventListener("click", startNewChat);
  document.getElementById("upload-notes-btn").addEventListener("click", () => {
    document.getElementById("upload-notes-input").click();
  });
  document.getElementById("upload-notes-input").addEventListener("change", handleFileUpload);
  document.getElementById("chat-form").addEventListener("submit", handleChatSubmit);
  document.getElementById("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      document.getElementById("chat-form").requestSubmit();
    }
  });
  document.getElementById("quiz-gen-form").addEventListener("submit", handleQuizGenerate);
  document.getElementById("refresh-analytics-btn").addEventListener("click", () => {
    loadTopicAnalytics();
    loadHealthAndSidebar();
  });
  document.getElementById("intent-test-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = document.getElementById("intent-test-input").value.trim();
    if (!msg) return;
    const out = document.getElementById("intent-test-result");
    try {
      const res = await api("/api/intent", {
        method: "POST",
        body: JSON.stringify({ message: msg }),
      });
      const probs = Object.entries(res.probabilities)
        .map(([k, v]) => `${k}: ${(v * 100).toFixed(1)}%`)
        .join(" • ");
      out.innerHTML = `<p style="margin-top:10px;">Predicted: <span class="badge ${esc(res.intent)}">${esc(res.intent)} (${(res.confidence * 100).toFixed(1)}%)</span> &nbsp; <span class="muted">${esc(probs)}</span></p>`;
    } catch (err) {
      out.innerHTML = `<p class="muted">Error: ${esc(err.message)}</p>`;
    }
  });

  wirePromptChips();
  loadHealthAndSidebar();
}

init();
