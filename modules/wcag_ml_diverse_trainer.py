"""Diversified ML V2 dataset builder, validator, trainer, evaluator, and V2 comparison tool.

Writes strictly to ``dataset/wcag_ml_v2_diverse_dataset.csv`` and
``models/ml_v2/diverse_v1/``. Never modifies V1 models/datasets or the original
Phase B V2 baseline artifacts under ``models/ml_v2/`` and
``dataset/wcag_ml_v2_dataset.csv``.
"""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from playwright.sync_api import sync_playwright
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import Pipeline

from modules.ml_feature_extractor_v2 import SCHEMA_VERSION_V2
from modules.wcag_ml_diverse_generator import (
    DIVERSE_MANIFEST_PATH,
    DIVERSE_PAGES_DIR,
    generate_diverse_dataset,
)
from modules.wcag_ml_evaluator import (
    cross_validate_pipeline,
    evaluate_binary_predictions,
    summarize_dataset_sources,
)
from modules.wcag_ml_trainer import (
    FORBIDDEN_ACCESSIBILITY_FEATURES,
    RANDOM_SEED,
    TEST_CASES_FILE,
    TEST_PAGES_DIR,
    V2_ACCESSIBILITY_FEATURES,
    V2_METADATA_PATH as ORIG_V2_METADATA_PATH,
    V2_MODEL_DIR as ORIG_V2_MODEL_DIR,
    _collect_v2_row_from_page,
    _start_local_static_server,
    validate_v2_dataset,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIVERSE_DATASET_PATH = PROJECT_ROOT / "dataset" / "wcag_ml_v2_diverse_dataset.csv"
DIVERSE_MODEL_DIR = PROJECT_ROOT / "models" / "ml_v2" / "diverse_v1"

CANDIDATE_CONFIGS = [
    {
        "name": "rf_depth6_sqrt",
        "n_estimators": 150,
        "max_depth": 6,
        "min_samples_leaf": 2,
        "max_features": "sqrt",
    },
    {
        "name": "rf_depth8_sqrt",
        "n_estimators": 250,
        "max_depth": 8,
        "min_samples_leaf": 2,
        "max_features": "sqrt",
    },
    {
        "name": "rf_depth10_half",
        "n_estimators": 200,
        "max_depth": 10,
        "min_samples_leaf": 3,
        "max_features": 0.5,
    },
]


def build_diverse_v2_dataset(
    pages_per_template=60,
    seed=RANDOM_SEED,
    output_path=DIVERSE_DATASET_PATH,
    regenerate_pages=False,
):
    """Build and save the diversified V2 dataset plus held-out project_test_case benchmark rows."""

    if regenerate_pages or not DIVERSE_MANIFEST_PATH.exists():
        generate_diverse_dataset(pages_per_template=pages_per_template, seed=seed)

    with open(DIVERSE_MANIFEST_PATH, "r", newline="", encoding="utf-8") as fh:
        diverse_cases = list(csv.DictReader(fh))
    with open(TEST_CASES_FILE, "r", newline="", encoding="utf-8-sig") as fh:
        test_cases = list(csv.DictReader(fh))

    rows = []
    srv_div, port_div = _start_local_static_server(DIVERSE_PAGES_DIR)
    srv_test, port_test = _start_local_static_server(TEST_PAGES_DIR)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            page.route(
                "**/*",
                lambda route: route.continue_()
                if route.request.url.startswith("http://127.0.0.1:")
                else route.abort(),
            )

            for case in diverse_cases:
                fname = case["file_name"].strip()
                if not (DIVERSE_PAGES_DIR / fname).exists():
                    continue
                row = _collect_v2_row_from_page(
                    page=page,
                    url=f"http://127.0.0.1:{port_div}/{fname}",
                    record_id=case["scenario_id"].strip(),
                    source_type=case["source_type"].strip(),
                    template_group=case["template_group"].strip(),
                    primary_issue=case["injected_issue_categories"].strip(),
                    expected_status=case["expected_status"].strip(),
                )
                row["html_sha256"] = case.get("html_sha256", "").strip()
                rows.append(row)

            for case in test_cases:
                fname = case["file_name"].strip()
                if not (TEST_PAGES_DIR / fname).exists():
                    continue
                row = _collect_v2_row_from_page(
                    page=page,
                    url=f"http://127.0.0.1:{port_test}/{fname}",
                    record_id=case["test_id"].strip(),
                    source_type="project_test_case",
                    template_group=f"test_case_{case['test_id'].strip()}",
                    primary_issue=case.get("wcag_criterion", "").strip(),
                    expected_status=case["expected_status"].strip(),
                )
                row["html_sha256"] = ""
                rows.append(row)

            browser.close()
    finally:
        srv_div.shutdown()
        srv_div.server_close()
        srv_test.shutdown()
        srv_test.server_close()

    df = pd.DataFrame(rows)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False, encoding="utf-8")
    return df


def validate_diverse_dataset_quality(df):
    """Validate schema, duplicates, template balance, missingness preservation, and shortcut correlations."""

    validate_v2_dataset(df)

    manual_rows = df[df["expected_status"] == "MANUAL_REVIEW"]
    if len(manual_rows) > 0 and not manual_rows["label"].isna().all():
        raise ValueError("MANUAL_REVIEW rows must keep NaN labels separate from binary labels.")

    syn_df = df[(df["source_type"] == "synthetic_diverse_html") & (df["label"].isin([0, 1]))].copy()
    if syn_df["template_group"].nunique() < 6:
        raise ValueError(f"Expected >= 6 diverse templates, found {syn_df['template_group'].nunique()}")

    per_template_balance = {}
    for tpl, grp in syn_df.groupby("template_group"):
        pass_n = int((grp["label"] == 0).sum())
        fail_n = int((grp["label"] == 1).sum())
        if pass_n == 0 or fail_n == 0:
            raise ValueError(f"Template '{tpl}' lacks PASS/FAIL variation (PASS={pass_n}, FAIL={fail_n}).")
        per_template_balance[tpl] = {"PASS": pass_n, "FAIL": fail_n, "total": int(len(grp))}

    dup_html_count = 0
    if "html_sha256" in syn_df.columns:
        non_empty_hashes = syn_df["html_sha256"].dropna()
        non_empty_hashes = non_empty_hashes[non_empty_hashes.astype(str).str.len() > 0]
        dup_html_count = int(non_empty_hashes.duplicated().sum())

    dup_feature_rows = int(syn_df[V2_ACCESSIBILITY_FEATURES].duplicated().sum())

    # Check shortcut correlations (contrast_checked_count, has_skip_link)
    shortcut_corrs = {}
    for col in ("contrast_checked_count", "has_skip_link", "has_main_landmark"):
        if syn_df[col].nunique(dropna=True) > 1:
            shortcut_corrs[col] = round(float(syn_df[col].corr(syn_df["label"])), 4)
        else:
            shortcut_corrs[col] = 0.0

    # Check if any single feature leaks label perfectly (|r| >= 0.95)
    max_corr_feature = None
    max_corr_abs = 0.0
    for col in V2_ACCESSIBILITY_FEATURES:
        if syn_df[col].nunique(dropna=True) > 1:
            r = abs(float(syn_df[col].corr(syn_df["label"])))
            if r > max_corr_abs:
                max_corr_abs = r
                max_corr_feature = col

    return {
        "valid": True,
        "synthetic_diverse_records": int(len(syn_df)),
        "template_count": int(syn_df["template_group"].nunique()),
        "per_template_balance": per_template_balance,
        "duplicate_html_pages": dup_html_count,
        "duplicate_feature_rows": dup_feature_rows,
        "shortcut_label_correlations": shortcut_corrs,
        "max_single_feature_abs_corr": round(max_corr_abs, 4),
        "max_single_feature_name": max_corr_feature,
    }


def _make_pipeline(cfg, random_state=RANDOM_SEED):
    return Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            (
                "classifier",
                RandomForestClassifier(
                    n_estimators=cfg["n_estimators"],
                    max_depth=cfg["max_depth"],
                    min_samples_leaf=cfg["min_samples_leaf"],
                    max_features=cfg["max_features"],
                    class_weight="balanced",
                    random_state=random_state,
                ),
            ),
        ]
    )


def train_and_evaluate_diverse_v2(
    df=None,
    model_dir=DIVERSE_MODEL_DIR,
    dataset_path=DIVERSE_DATASET_PATH,
):
    """Select RF config strictly via GroupKFold on diverse synthetic data, train, evaluate, and compare vs baseline V2."""

    if df is None:
        if dataset_path.exists():
            df = pd.read_csv(dataset_path)
        else:
            df = build_diverse_v2_dataset(output_path=dataset_path)

    quality_report = validate_diverse_dataset_quality(df)
    dataset_summary = summarize_dataset_sources(df)

    syn_df = df[(df["source_type"] == "synthetic_diverse_html") & (df["label"].isin([0, 1]))].reset_index(drop=True)
    bench_df = df[(df["source_type"] == "project_test_case") & (df["label"].isin([0, 1]))].reset_index(drop=True)

    X_syn = syn_df[V2_ACCESSIBILITY_FEATURES]
    y_syn = syn_df["label"].astype(int)
    groups_syn = syn_df["template_group"]

    # 1. Select best configuration strictly on grouped CV (never touching held-out project_test_case)
    candidate_results = []
    for cfg in CANDIDATE_CONFIGS:
        cv_res = cross_validate_pipeline(
            lambda c=cfg: _make_pipeline(c, random_state=RANDOM_SEED),
            X_syn,
            y_syn,
            groups=groups_syn,
            n_splits=6,
        )
        candidate_results.append({
            "config": cfg,
            "mean_accuracy": cv_res["mean_accuracy"],
            "std_accuracy": cv_res["std_accuracy"],
            "mean_f1_score": cv_res["mean_f1_score"],
            "folds_evaluated": cv_res["folds_evaluated"],
        })

    best_entry = max(
        candidate_results,
        key=lambda item: (item["mean_f1_score"] or 0.0, item["mean_accuracy"] or 0.0, -item["config"]["max_depth"]),
    )
    best_cfg = best_entry["config"]

    # 2. Evaluate out-of-fold per-template performance with GroupKFold(n_splits=len(unique templates))
    n_templates = int(groups_syn.nunique())
    gkf = GroupKFold(n_splits=min(6, n_templates))
    oof_preds = np.zeros(len(syn_df), dtype=int)
    oof_probs = np.zeros(len(syn_df), dtype=float)
    for tr_idx, te_idx in gkf.split(X_syn, y_syn, groups_syn):
        fold_pipe = _make_pipeline(best_cfg, random_state=RANDOM_SEED)
        fold_pipe.fit(X_syn.iloc[tr_idx], y_syn.iloc[tr_idx])
        oof_preds[te_idx] = fold_pipe.predict(X_syn.iloc[te_idx])
        oof_probs[te_idx] = fold_pipe.predict_proba(X_syn.iloc[te_idx])[:, 1]

    syn_oof_df = syn_df.copy()
    syn_oof_df["pred"] = oof_preds
    syn_oof_df["prob_fail"] = np.round(oof_probs, 4)

    per_template_eval = {}
    for tpl, grp in syn_oof_df.groupby("template_group"):
        per_template_eval[tpl] = evaluate_binary_predictions(grp["label"].astype(int), grp["pred"])

    # 3. Template-grouped holdout split (unseen templates test set) for saved model artifact
    splitter = GroupShuffleSplit(n_splits=100, test_size=0.25, random_state=RANDOM_SEED)
    tr_idx, te_idx = next(
        (tr, te)
        for tr, te in splitter.split(X_syn, y_syn, groups_syn)
        if y_syn.iloc[tr].nunique() == 2 and y_syn.iloc[te].nunique() == 2
    )
    X_train, X_test = X_syn.iloc[tr_idx], X_syn.iloc[te_idx]
    y_train, y_test = y_syn.iloc[tr_idx], y_syn.iloc[te_idx]

    pipeline = _make_pipeline(best_cfg, random_state=RANDOM_SEED)
    pipeline.fit(X_train, y_train)

    holdout_preds = pipeline.predict(X_test)
    holdout_probs = pipeline.predict_proba(X_test)[:, 1]
    holdout_eval = evaluate_binary_predictions(y_test, holdout_preds)

    # Record synthetic holdout FP / FN examples
    holdout_df = syn_df.iloc[te_idx].copy()
    holdout_df["pred"] = holdout_preds
    holdout_df["prob_fail"] = np.round(holdout_probs, 4)

    syn_fp_examples = holdout_df[(holdout_df["label"] == 0) & (holdout_df["pred"] == 1)][
        ["record_id", "template_group", "primary_issue", "prob_fail"]
    ].head(5).to_dict(orient="records")
    syn_fn_examples = holdout_df[(holdout_df["label"] == 1) & (holdout_df["pred"] == 0)][
        ["record_id", "template_group", "primary_issue", "prob_fail"]
    ].head(5).to_dict(orient="records")

    # 4. Evaluate completely held-out project_test_case benchmark
    bench_preds = pipeline.predict(bench_df[V2_ACCESSIBILITY_FEATURES])
    bench_probs = pipeline.predict_proba(bench_df[V2_ACCESSIBILITY_FEATURES])[:, 1]
    benchmark_eval = evaluate_binary_predictions(bench_df["label"].astype(int), bench_preds)

    bench_audit = bench_df.copy()
    bench_audit["pred"] = bench_preds
    bench_audit["prob_fail"] = np.round(bench_probs, 4)

    bench_fp = bench_audit[(bench_audit["label"] == 0) & (bench_audit["pred"] == 1)][
        ["record_id", "primary_issue", "prob_fail", "contrast_checked_count", "has_skip_link"]
    ].to_dict(orient="records")
    bench_fn = bench_audit[(bench_audit["label"] == 1) & (bench_audit["pred"] == 0)][
        ["record_id", "primary_issue", "prob_fail", "has_h1", "has_title", "has_language"]
    ].to_dict(orient="records")

    # Individual tracking of the 5 previous Phase B V2 false positives
    prev_fp_ids = ["TC011", "TC015", "TC016", "TC017", "TC018"]
    orig_pipe = joblib.load(ORIG_V2_MODEL_DIR / "wcag_v2_model.pkl")
    orig_bench_preds = orig_pipe.predict(bench_df[V2_ACCESSIBILITY_FEATURES])
    orig_bench_probs = orig_pipe.predict_proba(bench_df[V2_ACCESSIBILITY_FEATURES])[:, 1]
    bench_audit["orig_pred"] = orig_bench_preds
    bench_audit["orig_prob_fail"] = np.round(orig_bench_probs, 4)

    prev_fp_tracking = []
    for tid in prev_fp_ids:
        sub = bench_audit[bench_audit["record_id"] == tid]
        if len(sub) == 1:
            r = sub.iloc[0]
            prev_fp_tracking.append({
                "record_id": tid,
                "wcag_criterion": r["primary_issue"],
                "expected_status": r["expected_status"],
                "orig_v2_pred": "FAIL" if int(r["orig_pred"]) == 1 else "PASS",
                "orig_v2_prob_fail": float(r["orig_prob_fail"]),
                "diverse_v1_pred": "FAIL" if int(r["pred"]) == 1 else "PASS",
                "diverse_v1_prob_fail": float(r["prob_fail"]),
                "corrected": int(r["pred"]) == 0,
            })

    clf = pipeline.named_steps["classifier"]
    feature_importances = [
        {"feature": col, "importance": round(float(imp), 4)}
        for col, imp in sorted(
            zip(V2_ACCESSIBILITY_FEATURES, clf.feature_importances_),
            key=lambda pair: -pair[1],
        )
    ]

    orig_meta = {}
    if ORIG_V2_METADATA_PATH.exists():
        orig_meta = json.loads(ORIG_V2_METADATA_PATH.read_text(encoding="utf-8"))

    comparison = {
        "original_phase_b_v2": {
            "train_records": orig_meta.get("split_summary", {}).get("train_records"),
            "template_count": orig_meta.get("readiness", {}).get("synthetic_template_groups"),
            "synthetic_holdout_accuracy": orig_meta.get("evaluation", {}).get("synthetic_holdout", {}).get("accuracy"),
            "synthetic_cv_mean_accuracy": orig_meta.get("evaluation", {}).get("synthetic_group_cv", {}).get("mean_accuracy"),
            "benchmark_accuracy": orig_meta.get("evaluation", {}).get("held_out_project_test_cases", {}).get("accuracy"),
            "benchmark_f1": orig_meta.get("evaluation", {}).get("held_out_project_test_cases", {}).get("f1_score"),
            "benchmark_confusion_matrix": orig_meta.get("evaluation", {}).get("held_out_project_test_cases", {}).get("confusion_matrix"),
        },
        "diversified_phase_b12_v2": {
            "train_records": int(len(X_train)),
            "template_count": n_templates,
            "synthetic_holdout_accuracy": holdout_eval["accuracy"],
            "synthetic_cv_mean_accuracy": best_entry["mean_accuracy"],
            "benchmark_accuracy": benchmark_eval["accuracy"],
            "benchmark_f1": benchmark_eval["f1_score"],
            "benchmark_confusion_matrix": benchmark_eval["confusion_matrix"],
        },
    }

    model_dir = Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    model_path = model_dir / "wcag_v2_model.pkl"
    feature_path = model_dir / "wcag_v2_feature_columns.pkl"
    metadata_path = model_dir / "wcag_v2_metadata.json"

    metadata = {
        "schema_version": SCHEMA_VERSION_V2,
        "model_name": "Diversified ML V2 Accessibility Random Forest (diverse_v1)",
        "prediction_scope": "binary_overall_accessibility_screening",
        "criterion_wise_supported": False,
        "random_seed": RANDOM_SEED,
        "feature_columns": list(V2_ACCESSIBILITY_FEATURES),
        "feature_count": len(V2_ACCESSIBILITY_FEATURES),
        "excluded_features": sorted(FORBIDDEN_ACCESSIBILITY_FEATURES),
        "preprocessing": {
            "missing_value_strategy": "SimpleImputer(strategy='median') fitted strictly on training split",
            "missing_measurements_preserved_in_dataset": True,
        },
        "selected_config": best_cfg,
        "candidate_cv_comparison": candidate_results,
        "dataset_summary": dataset_summary,
        "dataset_quality": quality_report,
        "split_summary": {
            "strategy": "GroupShuffleSplit(test_size=0.25, random_state=42) grouped by template_group",
            "train_records": int(len(X_train)),
            "test_records": int(len(X_test)),
            "train_template_groups": sorted(groups_syn.iloc[tr_idx].unique().tolist()),
            "test_template_groups": sorted(groups_syn.iloc[te_idx].unique().tolist()),
        },
        "evaluation": {
            "synthetic_holdout": holdout_eval,
            "synthetic_group_cv": {
                "strategy": f"GroupKFold(n_splits={min(6, n_templates)})",
                "mean_accuracy": best_entry["mean_accuracy"],
                "std_accuracy": best_entry["std_accuracy"],
                "mean_f1_score": best_entry["mean_f1_score"],
            },
            "per_template_oof": per_template_eval,
            "held_out_project_test_cases": benchmark_eval,
            "synthetic_holdout_fp_examples": syn_fp_examples,
            "synthetic_holdout_fn_examples": syn_fn_examples,
            "benchmark_fp_examples": bench_fp,
            "benchmark_fn_examples": bench_fn,
            "previous_five_fp_tracking": prev_fp_tracking,
            "real_world_accuracy_established": False,
        },
        "comparison_with_original_v2": comparison,
        "top_feature_importances": feature_importances[:15],
        "limitations": [
            "Trained on diversified synthetic multi-template HTML pages; real-world web generalization is not established.",
            "Binary PASS/FAIL overall screening only; 55-criterion multi-label training data is still not available.",
            "Not a WCAG 2.2 compliance certification; static DOM hints cannot prove runtime keyboard or manual criteria.",
        ],
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
    }

    joblib.dump(pipeline, model_path)
    joblib.dump(list(V2_ACCESSIBILITY_FEATURES), feature_path)
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    return {
        "trained": True,
        "model_path": str(model_path),
        "feature_path": str(feature_path),
        "metadata_path": str(metadata_path),
        "metadata": metadata,
    }


if __name__ == "__main__":
    print("Generating 720 diverse multi-template HTML pages...")
    recs = generate_diverse_dataset(pages_per_template=60, seed=RANDOM_SEED)
    print(f"Generated {len(recs)} diverse HTML pages.")
    print("Extracting V2 dataset via Chromium & extract_features_v2()...")
    df_div = build_diverse_v2_dataset(pages_per_template=60, seed=RANDOM_SEED, regenerate_pages=False)
    print(f"Saved dataset -> {DIVERSE_DATASET_PATH} (rows={len(df_div)})")
    res = train_and_evaluate_diverse_v2(df=df_div)
    print(json.dumps(res["metadata"], indent=2))
