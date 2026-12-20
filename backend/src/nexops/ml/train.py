"""Train, evaluate and register the two ML models (run: ``python -m nexops.ml.train``).

- ticket_classifier: TF-IDF (word + character n-grams) + logistic regression, predicting the
  subcategory (which implies the category) and, separately, the priority from ticket text.
- sla_breach: gradient-boosted trees (XGBoost) predicting whether an open ticket will miss its
  resolution deadline, from a snapshot of what is known at that moment.

Training data is SYNTHETIC (no real ticket history exists yet). Evaluation uses a time-based
split: train on the oldest 80% of tickets, test on the newest 20%, the way a deployed model
meets the future. Every model is compared with a simple baseline and is only promoted to
production when it beats it. Runs are logged to MLflow when it is installed (``--extra ml``).
"""

from __future__ import annotations

import argparse
import json
import os
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.feature_extraction import DictVectorizer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import FeatureUnion, Pipeline
from xgboost import XGBClassifier

from nexops.core.config import Settings, get_settings
from nexops.ml.features import SlaSnapshot, classifier_text
from nexops.ml.registry import CLASSIFIER_MODEL, SLA_MODEL, register
from nexops.synthetic.generator import SyntheticTicket, generate_tickets

SNAPSHOTS_PER_TICKET = 3


@dataclass
class Result:
    name: str
    metrics: dict[str, Any]
    baseline: dict[str, Any]
    promoted: bool
    version: int | None = None
    mlflow_run_id: str | None = None


def _split(tickets: list[SyntheticTicket]) -> tuple[list[SyntheticTicket], list[SyntheticTicket]]:
    ordered = sorted(tickets, key=lambda t: t.created_at)
    cut = int(len(ordered) * 0.8)
    return ordered[:cut], ordered[cut:]


# ------------------------------------------------------------------ classifier


def _text_pipeline(balanced: bool) -> Pipeline:
    features = FeatureUnion(
        [
            ("words", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
            (
                "chars",
                TfidfVectorizer(
                    analyzer="char_wb", ngram_range=(3, 5), min_df=3, sublinear_tf=True
                ),
            ),
        ]
    )
    return Pipeline(
        [
            ("tfidf", features),
            (
                "clf",
                LogisticRegression(max_iter=2000, class_weight="balanced" if balanced else None),
            ),
        ]
    )


def _clf_metrics(y_true: list[str], y_pred: list[str]) -> dict[str, float]:
    return {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "macro_f1": round(float(f1_score(y_true, y_pred, average="macro", zero_division=0)), 4),
    }


def train_classifier(
    tickets: list[SyntheticTicket],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    train, test = _split(tickets)
    x_train = [classifier_text(t.title, t.description) for t in train]
    x_test = [classifier_text(t.title, t.description) for t in test]
    models: dict[str, Pipeline] = {}
    metrics: dict[str, Any] = {}
    baseline: dict[str, Any] = {}
    for target in ("subcategory", "priority"):
        y_train = [getattr(t, target) for t in train]
        y_test = [getattr(t, target) for t in test]
        # Subcategories are balanced for recall on rare ones; priority keeps the natural mix
        # (balancing it lowered accuracy below the majority baseline in evaluation).
        model = _text_pipeline(balanced=target == "subcategory").fit(x_train, y_train)
        models[target] = model
        for key, value in _clf_metrics(y_test, list(model.predict(x_test))).items():
            metrics[f"{target}_{key}"] = value
        majority = Counter(y_train).most_common(1)[0][0]
        for key, value in _clf_metrics(y_test, [majority] * len(y_test)).items():
            baseline[f"{target}_{key}"] = value
    category_of = {t.subcategory: t.category for t in tickets}
    metrics["test_tickets"] = len(test)
    payload = {"models": models, "category_of": category_of, "kind": CLASSIFIER_MODEL}
    return payload, metrics, baseline


# ------------------------------------------------------------------ SLA breach


def _snapshots(
    tickets: list[SyntheticTicket], end: datetime, rng: random.Random
) -> tuple[list[dict[str, Any]], list[int], list[str]]:
    """Open-ticket snapshots with labels; tickets with no known outcome at ``end`` are skipped."""
    by_group: dict[str, list[SyntheticTicket]] = defaultdict(list)
    for t in tickets:
        by_group[t.assignment_group].append(t)
    rows: list[dict[str, Any]] = []
    labels: list[int] = []
    refs: list[str] = []
    for t in tickets:
        if t.resolved_at is None and t.resolution_due_at > end:
            continue  # still open and not yet due: the label is not known
        stop = min(t.resolved_at or end, t.resolution_due_at)
        span = (stop - t.created_at).total_seconds()
        if span <= 60:
            continue
        for _ in range(SNAPSHOTS_PER_TICKET):
            at = t.created_at + timedelta(seconds=rng.uniform(0, span))
            load = sum(
                1
                for o in by_group[t.assignment_group]
                if o.created_at <= at
                and (o.resolved_at is None or o.resolved_at > at)
                and o is not t
            )
            snap = SlaSnapshot(
                priority=t.priority,
                severity=t.severity,
                category=t.category,
                subcategory=t.subcategory,
                group_open_load=load,
                created_at=t.created_at,
                resolution_due_at=t.resolution_due_at,
                at=at,
                responded=t.first_response_at <= at,
                text_length=len(t.description),
            )
            rows.append(snap.row())
            labels.append(int(t.sla_breached))
            refs.append(t.ticket_ref)
    return rows, labels, refs


def _sla_metrics(y: list[int], p: np.ndarray, threshold: float) -> dict[str, float]:
    pred = (p >= threshold).astype(int)
    return {
        "roc_auc": round(float(roc_auc_score(y, p)), 4),
        "pr_auc": round(float(average_precision_score(y, p)), 4),
        "brier": round(float(brier_score_loss(y, p)), 4),
        "precision_at_threshold": round(float(precision_score(y, pred, zero_division=0)), 4),
        "recall_at_threshold": round(float(recall_score(y, pred, zero_division=0)), 4),
    }


def train_sla(
    tickets: list[SyntheticTicket], end: datetime, seed: int, threshold: float
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    rng = random.Random(seed)  # noqa: S311  # nosec B311
    train, test = _split(tickets)
    cut = test[0].created_at
    # Training snapshots only use what had happened by the cut-off, so nothing leaks from
    # the test period.
    x_tr, y_tr, _ = _snapshots(train, cut, rng)
    x_te, y_te, _ = _snapshots(test, end, rng)
    model = Pipeline(
        [
            # DictVectorizer one-hot encodes strings ("priority=P1") and passes numbers through.
            ("vec", DictVectorizer(sparse=False)),
            (
                "xgb",
                XGBClassifier(
                    n_estimators=300,
                    max_depth=4,
                    learning_rate=0.05,
                    subsample=0.9,
                    colsample_bytree=0.9,
                    eval_metric="logloss",
                    random_state=seed,
                    n_jobs=2,
                ),
            ),
        ]
    )
    model.fit(x_tr, y_tr)
    p = model.predict_proba(x_te)[:, 1]
    metrics = _sla_metrics(y_te, p, threshold)
    metrics.update(
        train_snapshots=len(y_tr),
        test_snapshots=len(y_te),
        test_breach_rate=round(float(np.mean(y_te)), 4),
        threshold=threshold,
    )
    # Baseline: the historical breach rate of the ticket's priority (what a lookup table would say).
    rate: dict[str, list[int]] = defaultdict(list)
    for row, label in zip(x_tr, y_tr, strict=True):
        rate[row["priority"]].append(label)
    overall = float(np.mean(y_tr))
    base_p = np.array(
        [float(np.mean(rate[r["priority"]])) if rate[r["priority"]] else overall for r in x_te]
    )
    baseline = _sla_metrics(y_te, base_p, threshold)
    payload = {"model": model, "kind": SLA_MODEL, "threshold": threshold}
    return payload, metrics, baseline


# ------------------------------------------------------------------ orchestration


def _mlflow_run(
    settings: Settings,
    name: str,
    params: dict[str, Any],
    metrics: dict[str, Any],
    baseline: dict[str, Any],
) -> str | None:
    # MLflow sends anonymous usage telemetry by default; a local training run has no reason to.
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
    os.environ.setdefault("DO_NOT_TRACK", "true")
    try:
        import mlflow
    except ImportError:
        return None
    uri = settings.mlflow_tracking_uri
    if not uri or uri == "off":  # tracking switched off (tests, CI)
        return None
    if uri.startswith("sqlite:///") and not uri.startswith("sqlite:////"):
        Path(uri.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment("nexops-ai")
    with mlflow.start_run(run_name=name) as run:
        mlflow.log_params(params)
        mlflow.log_metrics({k: float(v) for k, v in metrics.items() if isinstance(v, int | float)})
        mlflow.log_metrics(
            {f"baseline_{k}": float(v) for k, v in baseline.items() if isinstance(v, int | float)}
        )
        mlflow.set_tag("training_data", params["training_data"])
        return str(run.info.run_id)


def run(
    *,
    days: int = 180,
    per_day: float = 37.0,
    seed: int = 42,
    settings: Settings | None = None,
    report: Path | None = None,
) -> list[Result]:
    from nexops.db.session import get_sessionmaker

    settings = settings or get_settings()
    end = datetime.now(UTC).replace(second=0, microsecond=0)
    tickets = generate_tickets(days=days, per_day=per_day, seed=seed, end=end)
    data = f"synthetic v1, {days} days, {len(tickets):,} tickets (seed {seed})"
    results: list[Result] = []
    with get_sessionmaker()() as db:
        clf_payload, clf_metrics, clf_base = train_classifier(tickets)
        promote = (
            clf_metrics["subcategory_macro_f1"] > clf_base["subcategory_macro_f1"]
            and clf_metrics["priority_macro_f1"] > clf_base["priority_macro_f1"]
        )
        run_id = _mlflow_run(
            settings,
            CLASSIFIER_MODEL,
            {"training_data": data, "model": "tfidf+logreg"},
            clf_metrics,
            clf_base,
        )
        row = register(
            db,
            settings,
            name=CLASSIFIER_MODEL,
            payload=clf_payload,
            metrics=clf_metrics,
            baseline_metrics=clf_base,
            training_data=data,
            promote=promote,
            mlflow_run_id=run_id,
        )
        results.append(
            Result(CLASSIFIER_MODEL, clf_metrics, clf_base, promote, row.version, run_id)
        )

        sla_payload, sla_metrics, sla_base = train_sla(
            tickets, end, seed, settings.sla_risk_threshold
        )
        promote = sla_metrics["roc_auc"] >= sla_base["roc_auc"] + 0.02
        run_id = _mlflow_run(
            settings,
            SLA_MODEL,
            {
                "training_data": data,
                "model": "xgboost",
                "snapshots_per_ticket": SNAPSHOTS_PER_TICKET,
            },
            sla_metrics,
            sla_base,
        )
        row = register(
            db,
            settings,
            name=SLA_MODEL,
            payload=sla_payload,
            metrics=sla_metrics,
            baseline_metrics=sla_base,
            training_data=data,
            promote=promote,
            mlflow_run_id=run_id,
        )
        results.append(Result(SLA_MODEL, sla_metrics, sla_base, promote, row.version, run_id))
        db.commit()
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(render_report(results, data))
    return results


def render_report(results: list[Result], data: str) -> str:
    lines = [
        "# Model evaluation (generated by `python -m nexops.ml.train --report`)",
        "",
        f"Training data: {data}. **All data is synthetic**, so these numbers show the pipeline",
        "works and beats a naive baseline on this data; they are not a claim about real tickets.",
        "Split: oldest 80% of tickets for training, newest 20% for testing (time-based).",
        "",
    ]
    for r in results:
        outcome = (
            "promoted to production"
            if r.promoted
            else "kept as candidate (did not beat the baseline)"
        )
        lines += [
            f"## {r.name} v{r.version}: {outcome}",
            "",
            "| Metric | Model | Baseline |",
            "|---|---|---|",
        ]
        for key, value in r.metrics.items():
            base = r.baseline.get(key, "")
            lines.append(f"| {key} | {value} | {base} |")
        lines += ["", f"MLflow run: {r.mlflow_run_id or 'not logged (mlflow not installed)'}", ""]
    lines += [
        "Notes",
        "",
        "- The classifier baseline always predicts the most common class. The SLA baseline uses",
        "  the historical breach rate of the ticket's priority.",
        "- Synthetic ticket text comes from templates, so subcategory accuracy is much higher",
        "  than it would be on real, messy tickets. Priority is harder because it also depends",
        "  on things the text does not say (for example the requester's role).",
        "",
    ]
    return "\n".join(lines)


def main() -> None:  # pragma: no cover - CLI wrapper
    parser = argparse.ArgumentParser(
        description="Train and register the NexOps AI ML models (synthetic data)"
    )
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--per-day", type=float, default=37.0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--report", type=Path, default=None, help="write a Markdown evaluation report"
    )
    parser.add_argument(
        "--if-missing",
        action="store_true",
        help="do nothing when production models already exist (used by start-api scripts)",
    )
    args = parser.parse_args()
    if args.if_missing:
        from nexops.db.session import get_sessionmaker
        from nexops.ml.registry import production

        with get_sessionmaker()() as db:
            if production(db, CLASSIFIER_MODEL) and production(db, SLA_MODEL):
                print("ML models already trained; nothing to do.")
                return
        print("Training the ML models once (about 15-30 seconds)...")
    for r in run(days=args.days, per_day=args.per_day, seed=args.seed, report=args.report):
        state = "production" if r.promoted else "candidate"
        print(f"{r.name} v{r.version} ({state})")
        print("  model:   ", json.dumps(r.metrics))
        print("  baseline:", json.dumps(r.baseline))


if __name__ == "__main__":  # pragma: no cover
    main()
