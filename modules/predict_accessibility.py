
import argparse
import os
import joblib

from modules.crawler import crawl_website
from modules.ml_feature_extractor import (
    extract_features,
    prepare_feature_dataframe,
)


# -----------------------------------------
# 1. PROJECT PATHS & MODEL REGISTRY
# -----------------------------------------

BASE_DIR = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)

DEFAULT_MODEL_TYPE = "synthetic"

MODEL_CONFIGS = {
    "synthetic": {
        "label": "Synthetic Random Forest",
        "model_path": os.path.join(
            BASE_DIR,
            "models",
            "random_forest_synthetic_model.pkl"
        ),
        "feature_path": os.path.join(
            BASE_DIR,
            "models",
            "synthetic_feature_columns.pkl"
        ),
    },
    "original": {
        "label": "Original Random Forest",
        "model_path": os.path.join(
            BASE_DIR,
            "models",
            "random_forest_model.pkl"
        ),
        "feature_path": os.path.join(
            BASE_DIR,
            "models",
            "feature_columns.pkl"
        ),
    },
}

MODEL_PATH = MODEL_CONFIGS[DEFAULT_MODEL_TYPE]["model_path"]
FEATURE_PATH = MODEL_CONFIGS[DEFAULT_MODEL_TYPE]["feature_path"]


def get_model_config(model_type=DEFAULT_MODEL_TYPE):
    """Return model metadata and file paths for the selected model type."""

    selected = (model_type or DEFAULT_MODEL_TYPE).strip().lower()

    if selected not in MODEL_CONFIGS:
        valid_options = ", ".join(MODEL_CONFIGS.keys())
        raise ValueError(
            f"Unsupported model '{model_type}'. Choose from: {valid_options}."
        )

    return selected, MODEL_CONFIGS[selected]


# -----------------------------------------
# 2. ACCESSIBILITY PREDICTION FUNCTION
# -----------------------------------------

def predict_accessibility(url, model_type=DEFAULT_MODEL_TYPE):

    print("\n===================================")
    print("   RIGHT ACCESS CHECK AI")
    print("===================================")

    try:
        selected_model, config = get_model_config(model_type)
    except ValueError as error:
        print(f"\nERROR: {error}")
        return None

    model_path = config["model_path"]
    feature_path = config["feature_path"]

    print("\nWebsite URL:", url)
    print("Selected Model:", f"{config['label']} ({selected_model})")

    # Check whether trained model exists
    if not os.path.exists(model_path):
        print(f"\nERROR: Trained model not found at {model_path}.")
        if selected_model == "synthetic":
            print("Please run: python -m modules.train_ml_model")
        return None

    if not os.path.exists(feature_path):
        print(f"\nERROR: Feature columns file not found at {feature_path}.")
        return None

    # ---------------------------------
    # STEP 1: CRAWL WEBSITE
    # ---------------------------------

    print("\nStep 1: Crawling website...")

    page_data = crawl_website(url)

    if not page_data:
        print("ERROR: Website crawling failed.")
        return None

    if page_data.get("error"):
        print("ERROR:", page_data.get("error"))
        return None

    print("Website crawled successfully!")

    # ---------------------------------
    # STEP 2: EXTRACT FEATURES
    # ---------------------------------

    print("\nStep 2: Extracting website features...")

    features = extract_features(page_data)

    if not features:
        print("ERROR: Feature extraction failed.")
        return None

    print("Features extracted successfully!")

    # ---------------------------------
    # STEP 3: LOAD TRAINED MODEL
    # ---------------------------------

    print("\nStep 3: Loading trained model...")

    model = joblib.load(model_path)

    feature_columns = joblib.load(feature_path)

    print(f"{config['label']} model loaded!")

    # ---------------------------------
    # STEP 4: VALIDATE & PREPARE INPUT DATA
    # ---------------------------------

    print("\nStep 4: Validating and preparing input data...")

    try:
        input_data = prepare_feature_dataframe(features, feature_columns)
    except ValueError as error:
        print(f"ERROR: {error}")
        return None

    # ---------------------------------
    # STEP 5: PREDICT ACCESSIBILITY
    # ---------------------------------

    print("\nStep 5: Predicting accessibility...")

    prediction = model.predict(input_data)[0]

    probabilities = model.predict_proba(input_data)[0]

    class_probabilities = dict(
        zip(model.classes_, probabilities)
    )

    # ---------------------------------
    # STEP 6: DISPLAY RESULT
    # ---------------------------------

    print("\n===================================")
    print("       PREDICTION RESULT")
    print("===================================")

    status_text = "FAIL" if prediction == 1 else "PASS"

    if prediction == 1:
        print("\nPredicted Status: FAIL")
        print("Potential accessibility issues detected.")

    else:
        print("\nPredicted Status: PASS")
        print("The model predicts a passing result.")

    print("\nPrediction probabilities:")

    for label, probability in class_probabilities.items():

        status = "FAIL" if label == 1 else "PASS"

        print(
            f"{status}: {probability * 100:.2f}%"
        )

    print("\n===================================")
    print("       PREDICTION COMPLETED")
    print("===================================")

    if selected_model == "synthetic":
        print(
            "\nNote: The synthetic model was trained and evaluated on "
            "generated webpages. Synthetic accuracy does not establish "
            "real-world accuracy or WCAG certification."
        )
    else:
        print(
            "\nNote: This is an experimental ML prediction, "
            "not WCAG certification."
        )

    return {
        "model": selected_model,
        "status": status_text,
        "pass_probability": round(class_probabilities.get(0, 0) * 100, 2),
        "fail_probability": round(class_probabilities.get(1, 0) * 100, 2),
        "feature_columns": list(input_data.columns),
    }


# -----------------------------------------
# 3. MAIN PROGRAM
# -----------------------------------------

if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Right Access Check AI CLI Predictor"
    )
    parser.add_argument(
        "--url",
        help="Website URL to evaluate"
    )
    parser.add_argument(
        "--model",
        choices=list(MODEL_CONFIGS.keys()),
        default=None,
        help="Model to use: synthetic (default) or original"
    )
    args = parser.parse_args()

    print("\nRIGHT ACCESS CHECK AI")
    print("--------------------")

    website_url = (
        args.url.strip()
        if args.url
        else input("\nEnter website URL: ").strip()
    )

    if args.model is not None:
        selected_model = args.model
    elif args.url:
        selected_model = DEFAULT_MODEL_TYPE
    else:
        choice = input(
            f"Select model [synthetic/original] (default: {DEFAULT_MODEL_TYPE}): "
        ).strip().lower()
        selected_model = choice or DEFAULT_MODEL_TYPE

    if website_url:

        predict_accessibility(website_url, model_type=selected_model)

    else:

        print("\nPlease enter a website URL.")
