"""Evaluation metrics and cross-validation reporting for ML V2 accessibility models."""

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import GroupKFold, StratifiedKFold


def evaluate_binary_predictions(y_true, y_pred):
    """Compute binary accessibility classification metrics and confusion matrix."""

    y_true_arr = np.asarray(list(y_true), dtype=int)
    y_pred_arr = np.asarray(list(y_pred), dtype=int)

    cm = confusion_matrix(y_true_arr, y_pred_arr, labels=[0, 1])
    tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))

    pass_count = int((y_true_arr == 0).sum())
    fail_count = int((y_true_arr == 1).sum())

    return {
        "support": int(len(y_true_arr)),
        "class_distribution": {"PASS": pass_count, "FAIL": fail_count},
        "accuracy": round(float(accuracy_score(y_true_arr, y_pred_arr)), 4),
        "precision": round(float(precision_score(y_true_arr, y_pred_arr, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true_arr, y_pred_arr, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_true_arr, y_pred_arr, zero_division=0)), 4),
        "confusion_matrix": [[tn, fp], [fn, tp]],
        "confusion_breakdown": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
    }


def cross_validate_pipeline(pipeline_factory, X, y, groups=None, n_splits=5):
    """Evaluate a preprocessing + classifier pipeline with grouped or stratified CV."""

    y_series = y.reset_index(drop=True)
    X_reset = X.reset_index(drop=True)

    if groups is not None:
        groups_reset = groups.reset_index(drop=True)
        unique_groups = int(groups_reset.nunique())
        splits = min(n_splits, unique_groups)
        if splits >= 2:
            cv = GroupKFold(n_splits=splits)
            split_iter = list(cv.split(X_reset, y_series, groups_reset))
            cv_strategy = f"GroupKFold(n_splits={splits})"
        else:
            split_iter = []
            cv_strategy = "insufficient_groups"
    else:
        min_class = int(y_series.value_counts().min()) if len(y_series) else 0
        splits = min(n_splits, min_class)
        if splits >= 2:
            cv = StratifiedKFold(n_splits=splits, shuffle=True, random_state=42)
            split_iter = list(cv.split(X_reset, y_series))
            cv_strategy = f"StratifiedKFold(n_splits={splits})"
        else:
            split_iter = []
            cv_strategy = "insufficient_class_support"

    fold_metrics = []
    for fold_idx, (tr_idx, te_idx) in enumerate(split_iter, start=1):
        y_tr = y_series.iloc[tr_idx]
        y_te = y_series.iloc[te_idx]
        if y_tr.nunique() < 2 or y_te.nunique() < 2:
            continue
        pipe = pipeline_factory()
        pipe.fit(X_reset.iloc[tr_idx], y_tr)
        preds = pipe.predict(X_reset.iloc[te_idx])
        metrics = evaluate_binary_predictions(y_te, preds)
        metrics["fold"] = fold_idx
        fold_metrics.append(metrics)

    if not fold_metrics:
        return {
            "strategy": cv_strategy,
            "folds_evaluated": 0,
            "mean_accuracy": None,
            "std_accuracy": None,
            "mean_f1_score": None,
            "folds": [],
        }

    accs = [m["accuracy"] for m in fold_metrics]
    f1s = [m["f1_score"] for m in fold_metrics]
    return {
        "strategy": cv_strategy,
        "folds_evaluated": len(fold_metrics),
        "mean_accuracy": round(float(np.mean(accs)), 4),
        "std_accuracy": round(float(np.std(accs)), 4),
        "mean_f1_score": round(float(np.mean(f1s)), 4),
        "folds": fold_metrics,
    }


def summarize_dataset_sources(df):
    """Summarize total rows, source_type breakdown, and binary/unlabelled counts."""

    source_counts = (
        df["source_type"].value_counts(dropna=False).to_dict()
        if "source_type" in df.columns
        else {}
    )
    labelled = df[df["label"].isin([0, 1])] if "label" in df.columns else df.iloc[0:0]
    unlabelled_count = int(len(df) - len(labelled))
    return {
        "total_records": int(len(df)),
        "labelled_binary_records": int(len(labelled)),
        "excluded_manual_or_unlabelled": unlabelled_count,
        "source_breakdown": {str(k): int(v) for k, v in source_counts.items()},
        "binary_class_distribution": {
            "PASS": int((labelled["label"] == 0).sum()) if len(labelled) else 0,
            "FAIL": int((labelled["label"] == 1).sum()) if len(labelled) else 0,
        },
        "is_real_world_dataset": False,
        "wcag_certification": False,
    }
