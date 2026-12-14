"""Standalone ML V2 prediction module with strict schema, order, and readiness checks."""

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from modules.ml_feature_extractor_v2 import (
    SCHEMA_VERSION_V2,
    extract_accessibility_feature_vector_v2,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_V2_MODEL_DIR = PROJECT_ROOT / "models" / "ml_v2"
FORBIDDEN_FEATURES = frozenset({"load_time", "http_status_code"})


def load_v2_artifacts(model_dir=DEFAULT_V2_MODEL_DIR):
    """Load ML V2 pipeline, feature list, and metadata without touching V1 models."""

    base = Path(model_dir)
    model_path = base / "wcag_v2_model.pkl"
    feature_path = base / "wcag_v2_feature_columns.pkl"
    metadata_path = base / "wcag_v2_metadata.json"

    missing = [str(p) for p in (model_path, feature_path, metadata_path) if not p.exists()]
    if missing:
        return {
            "loaded": False,
            "status": "NOT_TRAINED",
            "error": f"ML V2 model artifacts missing: {', '.join(missing)}",
        }

    try:
        pipeline = joblib.load(model_path)
        feature_columns = joblib.load(feature_path)
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except Exception as error:
        return {
            "loaded": False,
            "status": "ARTIFACT_ERROR",
            "error": f"Failed to load ML V2 artifacts: {error}",
        }

    if not isinstance(feature_columns, list) or not feature_columns:
        return {
            "loaded": False,
            "status": "INVALID_ARTIFACTS",
            "error": "Saved V2 feature column list is empty or malformed.",
        }

    if any(col in FORBIDDEN_FEATURES for col in feature_columns):
        return {
            "loaded": False,
            "status": "INVALID_ARTIFACTS",
            "error": "Saved V2 feature columns unexpectedly contain usability/performance fields.",
        }

    if not hasattr(pipeline, "predict") or not hasattr(pipeline, "predict_proba"):
        return {
            "loaded": False,
            "status": "INVALID_ARTIFACTS",
            "error": "Loaded V2 model artifact does not support predict/predict_proba.",
        }

    return {
        "loaded": True,
        "status": "READY",
        "pipeline": pipeline,
        "feature_columns": feature_columns,
        "metadata": metadata,
    }


def predict_accessibility_v2(
    features_v2_bundle,
    model_dir=DEFAULT_V2_MODEL_DIR,
    expected_feature_order=None,
):
    """Predict experimental ML V2 accessibility screening result from extract_features_v2() output.

    Validates schema version, exact feature column order, and DOM availability.
    Returns structured unavailable/mismatch/insufficient-evidence responses cleanly
    without altering V1 behavior or claiming WCAG certification.
    """

    if not isinstance(features_v2_bundle, dict) or not features_v2_bundle:
        return {
            "available": False,
            "status": "INVALID_INPUT",
            "error": "Input must be a non-empty dictionary returned by extract_features_v2().",
        }

    schema_ver = features_v2_bundle.get("schema_version")
    if schema_ver != SCHEMA_VERSION_V2:
        return {
            "available": False,
            "status": "SCHEMA_MISMATCH",
            "error": (
                f"Feature schema version mismatch: expected '{SCHEMA_VERSION_V2}', "
                f"received '{schema_ver}'."
            ),
        }

    artifacts = load_v2_artifacts(model_dir=model_dir)
    if not artifacts.get("loaded"):
        return {
            "available": False,
            "status": artifacts.get("status", "UNAVAILABLE"),
            "error": artifacts.get("error", "ML V2 model is not available."),
        }

    pipeline = artifacts["pipeline"]
    saved_cols = artifacts["feature_columns"]
    metadata = artifacts["metadata"]

    if metadata.get("schema_version") != schema_ver:
        return {
            "available": False,
            "status": "SCHEMA_MISMATCH",
            "error": (
                f"Model metadata schema '{metadata.get('schema_version')}' does not match "
                f"input schema '{schema_ver}'."
            ),
        }

    if expected_feature_order is not None and list(expected_feature_order) != list(saved_cols):
        return {
            "available": False,
            "status": "FEATURE_ORDER_MISMATCH",
            "error": "Provided expected_feature_order does not match saved ML V2 feature column order.",
        }

    dq = features_v2_bundle.get("data_quality") or {}
    avail = dq.get("availability") or {}
    missing = dq.get("missing_measurements") or {}
    ratios = features_v2_bundle.get("accessibility_ratios") or {}
    dom = features_v2_bundle.get("wcag_dom_signals") or {}

    flat_features = {}
    flat_features.update(ratios)
    flat_features.update(dom)
    flat_features["contrast_checked_count"] = dq.get("contrast_checked_count")
    flat_features["dom_measurement_available"] = avail.get("dom_measurement_available")
    flat_features["contrast_measurement_available"] = avail.get("contrast_measurement_available")
    flat_features["missing_contrast_measurements"] = missing.get("missing_contrast_measurements")
    flat_features["missing_dom"] = missing.get("missing_dom")

    missing_keys = [col for col in saved_cols if col not in flat_features]
    if missing_keys:
        return {
            "available": False,
            "status": "MISSING_FEATURES",
            "error": f"Input bundle is missing required V2 features: {', '.join(missing_keys)}",
        }

    if avail.get("dom_measurement_available") == 0 or missing.get("missing_dom") == 1:
        return {
            "available": False,
            "status": "INSUFFICIENT_EVIDENCE",
            "error": "DOM measurements are unavailable; cannot run ML V2 accessibility prediction.",
        }

    # Convert None -> np.nan so the saved SimpleImputer handles unmeasured runtime metrics cleanly
    ordered_row = {
        col: (np.nan if flat_features[col] is None else flat_features[col])
        for col in saved_cols
    }
    input_df = pd.DataFrame([ordered_row], columns=saved_cols)

    pred_val = int(pipeline.predict(input_df)[0])
    probs = pipeline.predict_proba(input_df)[0]
    classes = list(pipeline.named_steps["classifier"].classes_) if hasattr(pipeline, "named_steps") else list(pipeline.classes_)
    prob_map = dict(zip(classes, probs))

    pass_prob = round(float(prob_map.get(0, 0.0)) * 100.0, 2)
    fail_prob = round(float(prob_map.get(1, 0.0)) * 100.0, 2)
    status_label = "FAIL" if pred_val == 1 else "PASS"

    warnings = []
    if missing.get("missing_contrast_measurements") == 1:
        warnings.append(
            "Runtime color contrast measurements were unavailable; contrast features were imputed by the training pipeline."
        )
    if missing.get("missing_runtime_styles") == 1:
        warnings.append(
            "Playwright computed-style warnings were unavailable (offline/static HTML input)."
        )

    return {
        "available": True,
        "status": status_label,
        "pass_probability": pass_prob,
        "fail_probability": fail_prob,
        "schema_version": schema_ver,
        "prediction_scope": metadata.get("prediction_scope", "binary_overall_accessibility_screening"),
        "criterion_wise_supported": bool(metadata.get("criterion_wise_supported", False)),
        "feature_columns": list(saved_cols),
        "warnings": warnings,
        "disclaimer": (
            "Experimental ML V2 binary accessibility screening model trained on synthetic/local test HTML. "
            "Not a WCAG 2.2 certification or real-world compliance guarantee."
        ),
    }


def predict_from_crawl_data_v2(page_data, model_dir=DEFAULT_V2_MODEL_DIR):
    """Convenience wrapper extracting V2 features from crawl_data and running predict_accessibility_v2()."""

    bundle = {
        "schema_version": SCHEMA_VERSION_V2,
        **{
            k: v
            for k, v in __import__(
                "modules.ml_feature_extractor_v2", fromlist=["extract_features_v2"]
            ).extract_features_v2(page_data).items()
        },
    }
    return predict_accessibility_v2(bundle, model_dir=model_dir)
