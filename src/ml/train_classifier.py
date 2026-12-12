from __future__ import annotations

import argparse
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sentence_transformers import SentenceTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import train_test_split

from src.core.config import get_settings
from src.core.logger import get_logger

logger = get_logger(__name__)


def normalize_text(text: str) -> str:
    return " ".join(str(text).strip().split())


def train_severity_model(
    csv_path: Path,
    model_output_path: Path,
    embedding_model_name: str,
) -> dict[str, float]:
    if not csv_path.exists():
        raise FileNotFoundError(f"Training dataset not found at: {csv_path}")

    df = pd.read_csv(csv_path, encoding="utf-8")
    required_cols = {"text", "severity"}
    missing = required_cols - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns in CSV: {sorted(missing)}")

    df = df.dropna(subset=["text", "severity"]).copy()
    df["clean_text"] = df["text"].map(normalize_text)
    df = df[df["clean_text"] != ""].copy()

    if len(df) < 6:
        raise ValueError("Not enough rows to train and evaluate classifier.")

    logger.info("Encoding %d feedback samples with '%s'...", len(df), embedding_model_name)
    embedder = SentenceTransformer(embedding_model_name)
    embeddings: np.ndarray = embedder.encode(
        df["clean_text"].tolist(),
        batch_size=16,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    labels = df["severity"].astype(str).tolist()

    # Use stratify only if every class has at least 2 samples
    class_counts = pd.Series(labels).value_counts()
    can_stratify = bool((class_counts >= 2).all() and len(df) >= len(class_counts) * 2)

    X_train, X_test, y_train, y_test = train_test_split(
        embeddings,
        labels,
        test_size=0.25,
        random_state=42,
        stratify=labels if can_stratify else None,
    )

    classifier = LogisticRegression(max_iter=1000, random_state=42)
    classifier.fit(X_train, y_train)

    y_pred = classifier.predict(X_test)
    acc = float(accuracy_score(y_test, y_pred))
    macro_f1 = float(f1_score(y_test, y_pred, average="macro", zero_division=0))

    logger.info("Evaluation on holdout split -> Accuracy: %.4f | Macro F1: %.4f", acc, macro_f1)
    logger.info("\n%s", classification_report(y_test, y_pred, zero_division=0))

    model_output_path.parent.mkdir(parents=True, exist_ok=True)
    artifact = {
        "model": classifier,
        "embedding_model_name": embedding_model_name,
        "classes": list(classifier.classes_),
    }
    joblib.dump(artifact, model_output_path)
    logger.info("Saved trained classifier artifact to: %s", model_output_path)

    return {"accuracy": acc, "macro_f1": macro_f1}


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Train lightweight severity classifier.")
    parser.add_argument(
        "--csv",
        type=Path,
        default=settings.sample_feedbacks_path,
        help="Path to training CSV file",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=settings.classifier_model_path,
        help="Path to save trained model (.joblib)",
    )
    parser.add_argument(
        "--embedding-model",
        type=str,
        default=settings.local_embedding_model,
        help="Local sentence-transformers model name",
    )
    args = parser.parse_args()
    train_severity_model(
        csv_path=args.csv,
        model_output_path=args.out,
        embedding_model_name=args.embedding_model,
    )


if __name__ == "__main__":
    main()