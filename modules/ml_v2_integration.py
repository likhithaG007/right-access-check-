"""Shadow / experimental ML V2 integration module for Right Access Check AI.

Loads the diversified V2 Random Forest artifacts from
``models/ml_v2/diverse_v1/``, extracts V2 features via ``extract_features_v2()``,
validates schema and exact feature order without modifying or reordering
features, and returns non-blocking PASS/FAIL screening predictions and
probabilities. Never alters V1 predictions or Rule-Based WCAG 2.2 outcomes.
"""

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from modules.ml_feature_extractor_v2 import (
    SCHEMA_VERSION_V2,
    extract_accessibility_feature_vector_v2,
    extract_features_v2,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIVERSE_V1_MODEL_DIR = PROJECT_ROOT / "models" / "ml_v2" / "diverse_v1"
MODEL_VERSION_LABEL = "diversified_v1"
MODEL_STATUS_LABEL = "Experimental"
FORBIDDEN_ACCESSIBILITY_FEATURES = frozenset({"load_time", "http_status_code"})

PHASE_C_DISCLAIMER = (
    "This experimental machine learning prediction is based on synthetic and project-specific training data. "
    "It provides an additional website risk indicator and does not represent WCAG conformance or certification. "
    "Rule-based WCAG evaluation remains the primary assessment."
)


def _unavailable_response(status, error, model_version=MODEL_VERSION_LABEL):
    """Build a standardized non-blocking fallback payload when V2 cannot run."""

    return {
        "available": False,
        "status": status,
        "pass_probability": None,
        "fail_probability": None,
        "model_version": model_version,
        "model_status": MODEL_STATUS_LABEL,
        "schema_version": SCHEMA_VERSION_V2,
        "feature_count": 0,
        "feature_columns": [],
        "explanation": error,
        "warnings": [],
        "disclaimer": PHASE_C_DISCLAIMER,
        "error": error,
    }


def load_diverse_v2_artifacts(model_dir=DIVERSE_V1_MODEL_DIR):
    """Safely load diversified V2 model, feature columns, and metadata."""

    base = Path(model_dir)
    model_path = base / "wcag_v2_model.pkl"
    feature_path = base / "wcag_v2_feature_columns.pkl"
    metadata_path = base / "wcag_v2_metadata.json"

    missing = [p.name for p in (model_path, feature_path, metadata_path) if not p.exists()]
    if missing:
        return {
            "loaded": False,
            "status": "UNAVAILABLE",
            "error": f"Diversified V2 model artifact(s) missing: {', '.join(missing)}.",
        }

    try:
        pipeline = joblib.load(model_path)
        feature_columns = joblib.load(feature_path)
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except Exception as error:
        return {
            "loaded": False,
            "status": "ARTIFACT_LOAD_ERROR",
            "error": f"Failed to load diversified V2 model artifacts: {error}",
        }

    if not isinstance(feature_columns, list) or not feature_columns:
        return {
            "loaded": False,
            "status": "INVALID_ARTIFACTS",
            "error": "Saved V2 feature column list is empty or malformed.",
        }

    if not isinstance(metadata, dict):
        return {
            "loaded": False,
            "status": "INVALID_ARTIFACTS",
            "error": "Saved V2 metadata is malformed.",
        }

    meta_schema = metadata.get("schema_version")
    if meta_schema != SCHEMA_VERSION_V2:
        return {
            "loaded": False,
            "status": "SCHEMA_MISMATCH",
            "error": (
                f"Model metadata schema version '{meta_schema}' does not match "
                f"V2 extractor schema '{SCHEMA_VERSION_V2}'."
            ),
        }

    meta_columns = metadata.get("feature_columns")
    if meta_columns is not None and list(meta_columns) != list(feature_columns):
        return {
            "loaded": False,
            "status": "FEATURE_SCHEMA_MISMATCH",
            "error": "Metadata feature_columns do not match saved wcag_v2_feature_columns.pkl.",
        }

    if any(col in FORBIDDEN_ACCESSIBILITY_FEATURES for col in feature_columns):
        return {
            "loaded": False,
            "status": "INVALID_ARTIFACTS",
            "error": "Saved V2 feature columns contain disallowed performance/HTTP fields.",
        }

    if not hasattr(pipeline, "predict") or not hasattr(pipeline, "predict_proba"):
        return {
            "loaded": False,
            "status": "INVALID_ARTIFACTS",
            "error": "Loaded V2 pipeline does not expose predict/predict_proba.",
        }

    return {
        "loaded": True,
        "status": "READY",
        "pipeline": pipeline,
        "feature_columns": list(feature_columns),
        "metadata": metadata,
    }


def _build_short_explanation(predicted_label, bundle, missing_contrast):
    """Create a concise, evidence-grounded explanation from extracted V2 features."""

    ratios = bundle.get("accessibility_ratios") or {}
    dom = bundle.get("wcag_dom_signals") or {}
    observations = []

    ratio_labels = (
        ("missing_alt_ratio", "images missing alt text"),
        ("unnamed_button_ratio", "unnamed buttons"),
        ("unnamed_link_ratio", "empty/unnamed links"),
        ("unlabeled_field_ratio", "unlabeled form fields"),
        ("low_contrast_ratio", "low-contrast text elements"),
    )
    for key, desc in ratio_labels:
        val = ratios.get(key)
        if val is not None and val > 0:
            observations.append(f"{round(val * 100, 1)}% {desc}")

    dom_labels = (
        ("has_title", 0, "missing page title"),
        ("has_language", 0, "missing HTML language"),
        ("has_h1", 0, "missing H1 heading"),
        ("viewport_zoom_locked", 1, "viewport zoom restriction"),
        ("heading_skip_count", "pos", "heading level skips"),
        ("empty_heading_count", "pos", "empty headings"),
        ("tables_missing_th_count", "pos", "tables without <th> headers"),
        ("iframes_missing_title_count", "pos", "iframes missing titles"),
        ("videos_missing_captions_count", "pos", "videos missing captions"),
        ("label_in_name_mismatch_count", "pos", "label-in-name mismatches"),
        ("positive_tabindex_count", "pos", "positive tabindex attributes"),
        ("clickable_non_interactive_count", "pos", "clickable non-interactive markup"),
        ("focus_outline_hidden_count", "pos", "hidden focus outlines"),
        ("small_target_count", "pos", "undersized inline targets"),
    )
    for key, check_kind, label in dom_labels:
        val = dom.get(key)
        if val is None:
            continue
        if (check_kind == 0 and val == 0) or (check_kind == 1 and val == 1) or (check_kind == "pos" and val > 0):
            observations.append(label)

    if predicted_label == "FAIL":
        if observations:
            summary = f"Experimental V2 flagged accessibility risk signals ({', '.join(observations[:4])})."
        else:
            summary = "Experimental V2 detected structural similarity to high-risk patterns in the diversified training set."
    else:
        if observations:
            summary = f"Experimental V2 predicted PASS overall despite minor hints ({', '.join(observations[:3])}); inspect rule-based checks."
        else:
            summary = "Experimental V2 found zero measurable defect ratios across extracted V2 accessibility features."

    if missing_contrast:
        summary += " Runtime contrast was not measured and was imputed by the training pipeline."
    return summary


def predict_shadow_v2(page_data, model_dir=DIVERSE_V1_MODEL_DIR):
    """Run non-blocking experimental V2 prediction on crawl_data without altering V1 or WCAG 2.2 results."""

    try:
        artifacts = load_diverse_v2_artifacts(model_dir=model_dir)
        if not artifacts.get("loaded"):
            return _unavailable_response(
                status=artifacts.get("status", "UNAVAILABLE"),
                error=artifacts.get("error", "Diversified V2 model unavailable."),
            )

        pipeline = artifacts["pipeline"]
        saved_cols = artifacts["feature_columns"]

        bundle = extract_features_v2(page_data)
        if bundle.get("schema_version") != SCHEMA_VERSION_V2:
            return _unavailable_response(
                status="SCHEMA_MISMATCH",
                error=f"Extractor schema '{bundle.get('schema_version')}' != '{SCHEMA_VERSION_V2}'.",
            )

        acc_vector = extract_accessibility_feature_vector_v2(page_data)
        if list(acc_vector.keys()) != list(saved_cols):
            return _unavailable_response(
                status="FEATURE_SCHEMA_MISMATCH",
                error=(
                    "Extracted V2 feature schema or order does not match diversified model metadata. "
                    "Prediction halted to avoid feature misalignment."
                ),
            )

        dq = bundle.get("data_quality") or {}
        avail = dq.get("availability") or {}
        missing = dq.get("missing_measurements") or {}
        if avail.get("dom_measurement_available") == 0 or missing.get("missing_dom") == 1:
            return _unavailable_response(
                status="INSUFFICIENT_EVIDENCE",
                error="DOM measurements were unavailable; ML V2 cannot screen this input.",
            )

        # Preserve None -> np.nan for the saved SimpleImputer; reject unexpected non-numeric values
        ordered_row = {}
        for col in saved_cols:
            raw_val = acc_vector[col]
            if raw_val is None:
                ordered_row[col] = np.nan
            else:
                try:
                    num_val = float(raw_val)
                    if np.isnan(num_val) or np.isinf(num_val):
                        ordered_row[col] = np.nan if np.isnan(num_val) else None
                    else:
                        ordered_row[col] = num_val
                except (TypeError, ValueError):
                    return _unavailable_response(
                        status="INVALID_FEATURES",
                        error=f"Feature '{col}' contains non-numeric value.",
                    )
                if ordered_row[col] is None:
                    return _unavailable_response(
                        status="INVALID_FEATURES",
                        error=f"Feature '{col}' contains infinite value.",
                    )

        input_df = pd.DataFrame([ordered_row], columns=saved_cols)
        pred_val = int(pipeline.predict(input_df)[0])
        probs = pipeline.predict_proba(input_df)[0]
        clf = pipeline.named_steps["classifier"] if hasattr(pipeline, "named_steps") else pipeline
        prob_map = dict(zip(list(clf.classes_), probs))

        pass_prob = round(float(prob_map.get(0, 0.0)) * 100.0, 2)
        fail_prob = round(float(prob_map.get(1, 0.0)) * 100.0, 2)
        status_label = "FAIL" if pred_val == 1 else "PASS"

        warnings = []
        missing_contrast = missing.get("missing_contrast_measurements") == 1
        if missing_contrast:
            warnings.append("Runtime contrast measurements unavailable; imputed via training median.")

        return {
            "available": True,
            "status": status_label,
            "pass_probability": pass_prob,
            "fail_probability": fail_prob,
            "model_version": MODEL_VERSION_LABEL,
            "model_status": MODEL_STATUS_LABEL,
            "schema_version": SCHEMA_VERSION_V2,
            "feature_count": len(saved_cols),
            "feature_columns": list(saved_cols),
            "explanation": _build_short_explanation(status_label, bundle, missing_contrast),
            "warnings": warnings,
            "disclaimer": PHASE_C_DISCLAIMER,
            "error": None,
        }
    except Exception as error:
        return _unavailable_response(
            status="PREDICTION_ERROR",
            error=f"Experimental ML V2 prediction failed safely without affecting scan results: {error}",
        )
