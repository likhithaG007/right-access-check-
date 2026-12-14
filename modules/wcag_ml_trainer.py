"""Separate ML V2 dataset builder and Random Forest training pipeline.

Preserves all V1 models, feature columns, and datasets untouched. Writes V2
dataset and model artifacts exclusively under ``dataset/wcag_ml_v2_dataset.csv``
and ``models/ml_v2/``.
"""

import csv
import http.server
import json
import socketserver
import threading
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from playwright.sync_api import sync_playwright
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

from modules.crawler import extract_crawl_data_from_html
from modules.ml_feature_extractor_v2 import (
    SCHEMA_VERSION_V2,
    extract_accessibility_feature_vector_v2,
    extract_features_v2,
)
from modules.wcag_ml_evaluator import (
    cross_validate_pipeline,
    evaluate_binary_predictions,
    summarize_dataset_sources,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent

SYNTHETIC_PAGES_DIR = PROJECT_ROOT / "dataset" / "synthetic_pages"
SYNTHETIC_LABELS_FILE = PROJECT_ROOT / "dataset" / "synthetic_labels.csv"
TEST_PAGES_DIR = PROJECT_ROOT / "dataset" / "test_pages"
TEST_CASES_FILE = PROJECT_ROOT / "dataset" / "test_cases.csv"

V2_DATASET_PATH = PROJECT_ROOT / "dataset" / "wcag_ml_v2_dataset.csv"
V2_MODEL_DIR = PROJECT_ROOT / "models" / "ml_v2"
V2_MODEL_PATH = V2_MODEL_DIR / "wcag_v2_model.pkl"
V2_FEATURE_PATH = V2_MODEL_DIR / "wcag_v2_feature_columns.pkl"
V2_METADATA_PATH = V2_MODEL_DIR / "wcag_v2_metadata.json"

FORBIDDEN_ACCESSIBILITY_FEATURES = frozenset({"load_time", "http_status_code"})

V2_ACCESSIBILITY_FEATURES = [
    "missing_alt_ratio",
    "unnamed_button_ratio",
    "unnamed_link_ratio",
    "unlabeled_field_ratio",
    "low_contrast_ratio",
    "min_contrast_ratio",
    "has_title",
    "has_language",
    "has_h1",
    "has_main_landmark",
    "has_skip_link",
    "has_nav_landmark",
    "region_landmark_count",
    "heading_skip_count",
    "empty_heading_count",
    "fake_heading_warning_count",
    "tables_missing_th_count",
    "viewport_zoom_locked",
    "personal_inputs_missing_autocomplete",
    "label_in_name_mismatch_count",
    "iframes_missing_title_count",
    "videos_missing_captions_count",
    "positive_tabindex_count",
    "clickable_non_interactive_count",
    "focus_outline_hidden_count",
    "small_target_count",
    "contrast_checked_count",
    "dom_measurement_available",
    "contrast_measurement_available",
    "missing_contrast_measurements",
    "missing_dom",
]

RANDOM_SEED = 42


_COMPUTED_STYLE_JS = """
() => {
    const headingWarnings = [];
    document.querySelectorAll('p, div, span').forEach(element => {
        const style = window.getComputedStyle(element);
        const fontSize = parseFloat(style.fontSize);
        const fontWeight = style.fontWeight;
        const text = (element.innerText || '').trim();
        const isBold = fontWeight === 'bold' || parseInt(fontWeight, 10) >= 600;
        if (text && fontSize >= 20 && isBold) {
            headingWarnings.push({
                tag: element.tagName.toLowerCase(),
                text: text.substring(0, 200),
                font_size: style.fontSize,
                font_weight: fontWeight
            });
        }
    });

    const colorData = [];
    document.querySelectorAll('body, body *').forEach(element => {
        const style = window.getComputedStyle(element);
        if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) {
            return;
        }
        const text = Array.from(element.childNodes)
            .filter(node => node.nodeType === Node.TEXT_NODE)
            .map(node => node.textContent.trim())
            .filter(Boolean)
            .join(' ');
        if (!text || !style.color) {
            return;
        }
        let background = null;
        let current = element;
        while (current) {
            const bg = window.getComputedStyle(current).backgroundColor;
            if (bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent') {
                background = bg;
                break;
            }
            current = current.parentElement;
        }
        if (!background) {
            background = 'rgb(255, 255, 255)';
        }
        colorData.push({
            tag: element.tagName.toLowerCase(),
            text: text.substring(0, 500),
            color: style.color,
            background_color: background,
            font_size: style.fontSize,
            font_weight: style.fontWeight
        });
    });

    return {
        heading_warnings: headingWarnings,
        color_data: colorData.slice(0, 300)
    };
}
"""


def _start_local_static_server(directory):
    """Serve a local HTML dataset directory over loopback without touching external networks."""

    class _QuietHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(directory), **kwargs)

        def log_message(self, format, *args):
            pass

    server = socketserver.TCPServer(("127.0.0.1", 0), _QuietHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _collect_v2_row_from_page(page, url, record_id, source_type, template_group, primary_issue, expected_status):
    """Navigate one local HTML page in Chromium and extract V2 features while preserving missingness."""

    page.goto(url, wait_until="domcontentloaded", timeout=15000)
    html = page.content()
    runtime_data = page.evaluate(_COMPUTED_STYLE_JS)
    crawl_data = extract_crawl_data_from_html(
        html,
        url=url,
        base_data={
            "heading_warnings": runtime_data.get("heading_warnings", []),
            "color_data": runtime_data.get("color_data", []),
            "status_code": 200,
        },
    )

    bundle = extract_features_v2(crawl_data)
    acc_vector = extract_accessibility_feature_vector_v2(crawl_data)

    status_norm = str(expected_status or "").strip().upper()
    if status_norm == "PASS":
        binary_label = 0
    elif status_norm == "FAIL":
        binary_label = 1
    else:
        binary_label = np.nan

    row = {
        "record_id": record_id,
        "schema_version": bundle["schema_version"],
        "source_type": source_type,
        "template_group": template_group,
        "primary_issue": primary_issue,
        "expected_status": status_norm,
        "label": binary_label,
    }
    for col in V2_ACCESSIBILITY_FEATURES:
        # Preserve None as np.nan; never silently replace missing measurements with 0
        val = acc_vector.get(col)
        row[col] = np.nan if val is None else val
    return row


def build_v2_dataset(output_path=V2_DATASET_PATH):
    """Build and save the ML V2 dataset from existing synthetic_pages and test_pages."""

    if not SYNTHETIC_LABELS_FILE.exists():
        raise FileNotFoundError(f"Missing synthetic labels file: {SYNTHETIC_LABELS_FILE}")
    if not TEST_CASES_FILE.exists():
        raise FileNotFoundError(f"Missing test cases file: {TEST_CASES_FILE}")

    with open(SYNTHETIC_LABELS_FILE, "r", newline="", encoding="utf-8") as fh:
        syn_cases = list(csv.DictReader(fh))
    with open(TEST_CASES_FILE, "r", newline="", encoding="utf-8-sig") as fh:
        test_cases = list(csv.DictReader(fh))

    rows = []
    srv_syn, port_syn = _start_local_static_server(SYNTHETIC_PAGES_DIR)
    srv_test, port_test = _start_local_static_server(TEST_PAGES_DIR)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            # Keep local dataset extraction fast and deterministic by aborting third-party placeholder images
            page.route(
                "**/*",
                lambda route: route.continue_()
                if route.request.url.startswith("http://127.0.0.1:")
                else route.abort(),
            )

            for case in syn_cases:
                fname = case["file_name"].strip()
                if not (SYNTHETIC_PAGES_DIR / fname).exists():
                    continue
                rows.append(
                    _collect_v2_row_from_page(
                        page=page,
                        url=f"http://127.0.0.1:{port_syn}/{fname}",
                        record_id=case["synthetic_id"].strip(),
                        source_type="synthetic_html",
                        template_group=case["template_title"].strip(),
                        primary_issue=case["primary_issue"].strip(),
                        expected_status=case["expected_status"].strip(),
                    )
                )

            for case in test_cases:
                fname = case["file_name"].strip()
                if not (TEST_PAGES_DIR / fname).exists():
                    continue
                rows.append(
                    _collect_v2_row_from_page(
                        page=page,
                        url=f"http://127.0.0.1:{port_test}/{fname}",
                        record_id=case["test_id"].strip(),
                        source_type="project_test_case",
                        template_group=f"test_case_{case['test_id'].strip()}",
                        primary_issue=case.get("wcag_criterion", "").strip(),
                        expected_status=case["expected_status"].strip(),
                    )
                )

            browser.close()
    finally:
        srv_syn.shutdown()
        srv_syn.server_close()
        srv_test.shutdown()
        srv_test.server_close()

    df = pd.DataFrame(rows)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False, encoding="utf-8")
    return df


def validate_v2_dataset(df):
    """Validate V2 dataset schema version, feature columns, Forbidden columns, and labels."""

    required_meta = {"record_id", "schema_version", "source_type", "template_group", "expected_status", "label"}
    missing_meta = required_meta - set(df.columns)
    if missing_meta:
        raise ValueError(f"V2 dataset missing metadata columns: {sorted(missing_meta)}")

    for forbidden in FORBIDDEN_ACCESSIBILITY_FEATURES:
        if forbidden in V2_ACCESSIBILITY_FEATURES:
            raise ValueError(f"Forbidden feature '{forbidden}' present in V2_ACCESSIBILITY_FEATURES.")

    missing_features = [col for col in V2_ACCESSIBILITY_FEATURES if col not in df.columns]
    if missing_features:
        raise ValueError(f"V2 dataset missing expected feature columns: {missing_features}")

    schemas = set(df["schema_version"].dropna().astype(str).unique())
    if schemas != {SCHEMA_VERSION_V2}:
        raise ValueError(f"Unexpected V2 schema version(s): {schemas}")

    return True


def check_data_readiness(df):
    """Determine whether the V2 dataset meets minimum size, group, and class-balance thresholds."""

    syn_df = df[(df["source_type"] == "synthetic_html") & (df["label"].isin([0, 1]))].copy()
    reasons = []

    if len(syn_df) < 50:
        reasons.append(f"Insufficient synthetic binary records ({len(syn_df)} < 50).")
    if syn_df["label"].nunique() < 2:
        reasons.append("Binary PASS/FAIL classes are not both represented.")
    if syn_df["template_group"].nunique() < 3:
        reasons.append(f"Insufficient distinct template groups ({syn_df['template_group'].nunique()} < 3).")

    pass_count = int((syn_df["label"] == 0).sum()) if len(syn_df) else 0
    fail_count = int((syn_df["label"] == 1).sum()) if len(syn_df) else 0
    if min(pass_count, fail_count) < 15:
        reasons.append(f"Minority class count too small (PASS={pass_count}, FAIL={fail_count}).")

    return {
        "ready_for_binary_experimental_training": len(reasons) == 0,
        "ready_for_criterion_wise_training": False,
        "criterion_wise_blocker": (
            "Existing synthetic_labels.csv records only 7 isolated single-defect categories on one "
            "template family and test_cases.csv has only 20 small rows; multi-label 55-criterion "
            "ground truth is unavailable."
        ),
        "synthetic_binary_records": int(len(syn_df)),
        "synthetic_template_groups": int(syn_df["template_group"].nunique()) if len(syn_df) else 0,
        "benchmark_binary_records": int(
            len(df[(df["source_type"] == "project_test_case") & (df["label"].isin([0, 1]))])
        ),
        "reasons": reasons,
    }


def _build_v2_pipeline(random_state=RANDOM_SEED):
    """Construct the documented preprocessing + Random Forest pipeline for V2."""

    return Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            (
                "classifier",
                RandomForestClassifier(
                    n_estimators=150,
                    max_depth=6,
                    min_samples_leaf=2,
                    class_weight="balanced",
                    random_state=random_state,
                ),
            ),
        ]
    )


def train_v2_model(df=None, model_dir=V2_MODEL_DIR, dataset_path=V2_DATASET_PATH):
    """Train, cross-validate, evaluate, and save experimental ML V2 artifacts when data is ready."""

    if df is None:
        if dataset_path.exists():
            df = pd.read_csv(dataset_path)
        else:
            df = build_v2_dataset(output_path=dataset_path)

    validate_v2_dataset(df)
    readiness = check_data_readiness(df)
    dataset_summary = summarize_dataset_sources(df)

    if not readiness["ready_for_binary_experimental_training"]:
        return {
            "trained": False,
            "readiness": readiness,
            "dataset_summary": dataset_summary,
            "message": "Training stopped: dataset failed readiness checks.",
        }

    syn_df = df[(df["source_type"] == "synthetic_html") & (df["label"].isin([0, 1]))].reset_index(drop=True)
    bench_df = df[(df["source_type"] == "project_test_case") & (df["label"].isin([0, 1]))].reset_index(drop=True)

    X_syn = syn_df[V2_ACCESSIBILITY_FEATURES]
    y_syn = syn_df["label"].astype(int)
    groups_syn = syn_df["template_group"]

    # Deterministic template-grouped split preventing synthetic variant leakage
    from sklearn.model_selection import GroupShuffleSplit

    splitter = GroupShuffleSplit(n_splits=100, test_size=0.20, random_state=RANDOM_SEED)
    chosen_split = None
    for tr_idx, te_idx in splitter.split(X_syn, y_syn, groups_syn):
        if y_syn.iloc[tr_idx].nunique() == 2 and y_syn.iloc[te_idx].nunique() == 2:
            chosen_split = (tr_idx, te_idx)
            break

    if chosen_split is None:
        return {
            "trained": False,
            "readiness": readiness,
            "dataset_summary": dataset_summary,
            "message": "Training stopped: could not construct a valid grouped split with both classes.",
        }

    tr_idx, te_idx = chosen_split
    X_train, X_test = X_syn.iloc[tr_idx], X_syn.iloc[te_idx]
    y_train, y_test = y_syn.iloc[tr_idx], y_syn.iloc[te_idx]

    pipeline = _build_v2_pipeline(random_state=RANDOM_SEED)
    pipeline.fit(X_train, y_train)

    test_preds = pipeline.predict(X_test)
    synthetic_holdout_eval = evaluate_binary_predictions(y_test, test_preds)

    cv_eval = cross_validate_pipeline(
        lambda: _build_v2_pipeline(random_state=RANDOM_SEED),
        X_syn,
        y_syn,
        groups=groups_syn,
        n_splits=5,
    )

    benchmark_eval = None
    if len(bench_df) > 0:
        X_bench = bench_df[V2_ACCESSIBILITY_FEATURES]
        y_bench = bench_df["label"].astype(int)
        bench_preds = pipeline.predict(X_bench)
        benchmark_eval = evaluate_binary_predictions(y_bench, bench_preds)

    clf = pipeline.named_steps["classifier"]
    feature_importances = [
        {"feature": col, "importance": round(float(imp), 4)}
        for col, imp in sorted(
            zip(V2_ACCESSIBILITY_FEATURES, clf.feature_importances_),
            key=lambda pair: -pair[1],
        )
    ]

    model_dir = Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    model_path = model_dir / "wcag_v2_model.pkl"
    feature_path = model_dir / "wcag_v2_feature_columns.pkl"
    metadata_path = model_dir / "wcag_v2_metadata.json"

    metadata = {
        "schema_version": SCHEMA_VERSION_V2,
        "model_name": "Experimental ML V2 Accessibility Random Forest",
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
        "classifier": {
            "type": "RandomForestClassifier",
            "n_estimators": 150,
            "max_depth": 6,
            "min_samples_leaf": 2,
            "class_weight": "balanced",
        },
        "dataset_summary": dataset_summary,
        "readiness": readiness,
        "split_summary": {
            "strategy": "GroupShuffleSplit(test_size=0.20, random_state=42) grouped by template_group",
            "train_records": int(len(X_train)),
            "test_records": int(len(X_test)),
            "train_template_groups": sorted(groups_syn.iloc[tr_idx].unique().tolist()),
            "test_template_groups": sorted(groups_syn.iloc[te_idx].unique().tolist()),
        },
        "evaluation": {
            "synthetic_holdout": synthetic_holdout_eval,
            "synthetic_group_cv": cv_eval,
            "held_out_project_test_cases": benchmark_eval,
            "real_world_accuracy_established": False,
        },
        "top_feature_importances": feature_importances[:12],
        "limitations": [
            "Trained on synthetic single-issue HTML templates and evaluated against 18 held-out local test pages.",
            "Does not establish real-world web generalization or formal WCAG 2.2 AA certification.",
            "Predicts overall binary PASS/FAIL screening risk only; 55-criterion multi-label ground truth is not yet available.",
            "Static/offline HTML without Playwright computed styles has missing contrast measurements imputed by training medians.",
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
    print("Building V2 dataset from synthetic_pages and test_pages...")
    dataset_df = build_v2_dataset()
    print(f"Saved V2 dataset: {V2_DATASET_PATH} (rows={len(dataset_df)})")
    outcome = train_v2_model(df=dataset_df)
    print(json.dumps(outcome.get("metadata", outcome), indent=2))
