"""
Main purpose: Trains a TF-IDF + Logistic Regression intent classifier on
intents.csv (labels: question, quiz, chat), prints evaluation metrics and a
confusion matrix, and saves the trained pipeline to models/intent_classifier.joblib.

Note: intents.csv contains unquoted commas inside some utterance texts, so each
line is split from the right with rsplit(",", 1) without modifying the dataset.
"""

import json
from collections import Counter
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
)
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.pipeline import Pipeline

DATA_PATH = Path("intents.csv")
MODEL_DIR = Path("models")
MODEL_PATH = MODEL_DIR / "intent_classifier.joblib"
METRICS_PATH = MODEL_DIR / "intent_metrics.json"
VALID_LABELS = ("chat", "question", "quiz")


def load_dataset(path: Path) -> tuple[list[str], list[str], list[tuple[int, str]]]:
    """Load (text, label) pairs using rsplit(',', 1) and record malformed lines."""
    texts: list[str] = []
    labels: list[str] = []
    skipped: list[tuple[int, str]] = []

    with path.open(encoding="utf-8") as f:
        for line_no, raw_line in enumerate(f, start=1):
            line = raw_line.strip()
            if not line:
                skipped.append((line_no, "empty line"))
                continue
            if "," not in line:
                skipped.append((line_no, f"missing comma/label: {line}"))
                continue
            text, label = line.rsplit(",", 1)
            text = text.strip()
            label = label.strip().lower()
            if not text or label not in VALID_LABELS:
                skipped.append((line_no, f"invalid label '{label}': {line}"))
                continue
            texts.append(text)
            labels.append(label)

    return texts, labels, skipped


def build_pipeline() -> Pipeline:
    """Create the TF-IDF + Logistic Regression classification pipeline."""
    return Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    ngram_range=(1, 2),
                    sublinear_tf=True,
                    lowercase=True,
                    strip_accents="unicode",
                    min_df=1,
                ),
            ),
            (
                "clf",
                LogisticRegression(
                    max_iter=1000,
                    class_weight="balanced",
                    alpha=0.5,
                    random_state=42,
                ),
            ),
        ]
    )


def format_confusion_matrix(cm, labels: tuple[str, ...]) -> str:
    """Format confusion matrix with aligned row (actual) and column (predicted) labels."""
    width = max(len(lbl) for lbl in labels) + 2
    header = " " * (width + 10) + "".join(f"{lbl:>{width}}" for lbl in labels)
    lines = ["Actual \\ Pred", header]
    for label, row in zip(labels, cm):
        values = "".join(f"{val:>{width}}" for val in row)
        lines.append(f"{label:>{width + 10}}{values}")
    return "\n".join(lines)


def main() -> None:
    if not DATA_PATH.exists():
        raise FileNotFoundError(f"Dataset not found: {DATA_PATH}")

    texts, labels, skipped = load_dataset(DATA_PATH)
    dist = dict(sorted(Counter(labels).items()))

    print(f"Loaded {len(texts)} valid samples from {DATA_PATH}")
    print(f"Label distribution: {dist}")
    if skipped:
        print(f"Skipped {len(skipped)} malformed line(s) (intents.csv left untouched):")
        for line_no, reason in skipped:
            print(f"  - line {line_no}: {reason}")

    X_train, X_test, y_train, y_test = train_test_split(
        texts,
        labels,
        test_size=0.2,
        random_state=42,
        stratify=labels,
    )

    pipeline = build_pipeline()
    pipeline.fit(X_train, y_train)
    y_pred = pipeline.predict(X_test)

    test_acc = accuracy_score(y_test, y_pred)
    cm = confusion_matrix(y_test, y_pred, labels=list(VALID_LABELS))
    report_text = classification_report(
        y_test, y_pred, labels=list(VALID_LABELS), digits=4, zero_division=0
    )

    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    cv_scores = cross_val_score(build_pipeline(), texts, labels, cv=cv, scoring="accuracy")

    print(f"\nHold-out Test Split ({len(X_test)} samples, stratified 80/20)")
    print(f"Test Accuracy: {test_acc:.4f} ({test_acc * 100:.2f}%)")
    print(
        f"5-Fold Stratified CV Accuracy: {cv_scores.mean():.4f} +/- {cv_scores.std():.4f} "
        f"(folds: {[round(float(s), 4) for s in cv_scores]})"
    )
    print("\nClassification Report:")
    print(report_text)
    print("Confusion Matrix:")
    print(format_confusion_matrix(cm, VALID_LABELS))

    # Refit on the full dataset before saving the production routing artifact
    final_pipeline = build_pipeline()
    final_pipeline.fit(texts, labels)

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(final_pipeline, MODEL_PATH)

    metrics = {
        "model": "TfidfVectorizer(ngram_range=(1,2), sublinear_tf=True) + LogisticRegression(class_weight='balanced', alpha=0.5)",
        "dataset": str(DATA_PATH),
        "total_valid_samples": len(texts),
        "skipped_lines": [{"line": n, "reason": r} for n, r in skipped],
        "label_distribution": dist,
        "labels": list(VALID_LABELS),
        "test_size": len(X_test),
        "train_size": len(X_train),
        "test_accuracy": round(float(test_acc), 4),
        "cv_5fold_mean": round(float(cv_scores.mean()), 4),
        "cv_5fold_std": round(float(cv_scores.std()), 4),
        "cv_5fold_scores": [round(float(s), 4) for s in cv_scores],
        "confusion_matrix": cm.tolist(),
    }
    METRICS_PATH.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")

    print(f"\nSaved trained model artifact to: {MODEL_PATH}")
    print(f"Saved evaluation metrics to:    {METRICS_PATH}")


if __name__ == "__main__":
    main()
