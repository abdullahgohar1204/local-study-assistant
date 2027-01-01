import { useCallback, useEffect, useState } from "react";
import { apiJson } from "../lib/api";
import { IconChart, IconRefresh, IconSparkle } from "./Icons";
import { EmptyState, ErrorBanner, LoadingState } from "./Feedback";

export default function AnalyticsTab({ intentMetrics, onRefreshHealth }) {
  const [topics, setTopics] = useState([]);
  const [loadingTopics, setLoadingTopics] = useState(true);
  const [topicsError, setTopicsError] = useState("");

  const [testInput, setTestInput] = useState("");
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [testError, setTestError] = useState("");

  const loadTopics = useCallback(async () => {
    setLoadingTopics(true);
    setTopicsError("");
    try {
      const data = await apiJson("/api/analytics/topics");
      setTopics(data);
    } catch (err) {
      setTopicsError(err.message);
    } finally {
      setLoadingTopics(false);
    }
  }, []);

  useEffect(() => {
    loadTopics();
  }, [loadTopics]);

  const handleRefresh = () => {
    loadTopics();
    onRefreshHealth();
  };

  const handleTestIntent = async (e) => {
    e.preventDefault();
    const msg = testInput.trim();
    if (!msg || testing) return;
    setTesting(true);
    setTestError("");
    try {
      const res = await apiJson("/api/intent", {
        method: "POST",
        body: JSON.stringify({ message: msg }),
      });
      setTestResult(res);
    } catch (err) {
      setTestError(err.message);
    } finally {
      setTesting(false);
    }
  };

  const labels = intentMetrics?.labels || [];
  const cm = intentMetrics?.confusion_matrix || [];

  return (
    <section className="tab-panel">
      <header className="panel-header">
        <div>
          <h2>Weak-Topic Analytics &amp; Intent Classifier</h2>
          <p>
            Live PostgreSQL view metrics alongside TF-IDF + Logistic Regression
            evaluation results.
          </p>
        </div>
        <button type="button" className="ghost-btn" onClick={handleRefresh}>
          <IconRefresh size={14} /> Refresh
        </button>
      </header>

      <div className="split-grid">
        <div className="card">
          <h3>
            Weak-Topic Performance (<code>v_topic_performance</code>)
          </h3>
          <p className="muted card-sub">
            Topics below 70% accuracy are flagged for revision.
          </p>
          {topicsError && (
            <ErrorBanner message={topicsError} onRetry={loadTopics} />
          )}
          {loadingTopics ? (
            <LoadingState label="Computing topic accuracy..." />
          ) : topics.length ? (
            <div className="topic-bars">
              {topics.map((r) => (
                <div key={r.topic_id} className="topic-bar-row">
                  <div className="topic-bar-head">
                    <strong>{r.topic_name}</strong>
                    <span className="topic-bar-meta">
                      <span>
                        {r.correct_count}/{r.total_answered} ({r.accuracy_pct}%)
                      </span>
                      <span
                        className={`badge ${r.needs_revision ? "warn" : "ok"}`}
                      >
                        {r.needs_revision ? "Needs Revision" : "Strong"}
                      </span>
                    </span>
                  </div>
                  <div className="bar-track">
                    <div
                      className={`bar-fill ${r.needs_revision ? "weak" : "strong"}`}
                      style={{ width: `${Math.min(100, r.accuracy_pct)}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={<IconChart size={22} />}
              title="No topic data yet"
              subtitle="Complete a quiz to populate per-topic mastery tracking."
            />
          )}
        </div>

        <div className="card">
          <h3>Intent Classifier Evaluation</h3>
          {!intentMetrics ? (
            <p className="muted">
              Run <code>train_intent.py</code> to generate intent metrics.
            </p>
          ) : (
            <>
              <div className="metrics-kpi-row">
                <div className="kpi-chip">
                  <span className="kpi-label">Test Accuracy</span>
                  <strong className="kpi-value ok-text">
                    {(intentMetrics.test_accuracy * 100).toFixed(2)}%
                  </strong>
                </div>
                <div className="kpi-chip">
                  <span className="kpi-label">5-Fold CV</span>
                  <strong className="kpi-value">
                    {(intentMetrics.cv_5fold_mean * 100).toFixed(2)}%
                    <span className="muted">
                      {" "}
                      ± {(intentMetrics.cv_5fold_std * 100).toFixed(2)}%
                    </span>
                  </strong>
                </div>
                <div className="kpi-chip">
                  <span className="kpi-label">Samples</span>
                  <strong className="kpi-value">
                    {intentMetrics.total_valid_samples}
                  </strong>
                </div>
              </div>

              <p className="muted card-sub">
                <strong>Model:</strong> {intentMetrics.model}
              </p>
              <p className="muted card-sub">
                <strong>Labels:</strong>{" "}
                {Object.entries(intentMetrics.label_distribution || {})
                  .map(([k, v]) => `${k}: ${v}`)
                  .join(" • ")}
              </p>

              <div className="table-wrap">
                <table className="cm-table">
                  <thead>
                    <tr>
                      <th>Actual \ Pred</th>
                      {labels.map((l) => (
                        <th key={l}>{l}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {cm.map((row, i) => (
                      <tr key={labels[i]}>
                        <th>{labels[i]}</th>
                        {row.map((val, j) => (
                          <td
                            key={j}
                            className={i === j ? "cm-diag" : ""}
                          >
                            {val}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>

      <div className="card">
        <h3>
          <IconSparkle size={15} /> Test Intent Router Live
        </h3>
        <form className="inline-form" onSubmit={handleTestIntent}>
          <input
            type="text"
            value={testInput}
            onChange={(e) => setTestInput(e.target.value)}
            placeholder="Type any message to inspect predicted intent & class probabilities..."
            required
          />
          <button
            type="submit"
            className="btn-primary"
            disabled={testing || !testInput.trim()}
          >
            {testing ? "Classifying..." : "Classify"}
          </button>
        </form>
        {testError && (
          <ErrorBanner message={testError} onDismiss={() => setTestError("")} />
        )}
        {testResult && (
          <div className="intent-result-box">
            <div className="intent-result-head">
              <span>Predicted intent:</span>
              <span className={`badge ${testResult.intent}`}>
                {testResult.intent} ({(testResult.confidence * 100).toFixed(1)}%)
              </span>
            </div>
            <div className="prob-grid">
              {Object.entries(testResult.probabilities || {}).map(([k, v]) => (
                <div key={k} className="prob-row">
                  <span className="prob-label">{k}</span>
                  <div className="bar-track">
                    <div
                      className={`bar-fill prob-${k}`}
                      style={{ width: `${Math.max(1, v * 100)}%` }}
                    />
                  </div>
                  <span className="prob-pct">{(v * 100).toFixed(1)}%</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
