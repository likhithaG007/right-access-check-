
import pandas as pd
import joblib

from pathlib import Path
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupShuffleSplit
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix,
    classification_report
)

# Project paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent

FEATURE_DATASET = PROJECT_ROOT / "dataset" / "synthetic_features.csv"
LABEL_DATASET = PROJECT_ROOT / "dataset" / "synthetic_labels.csv"

MODEL_FOLDER = PROJECT_ROOT / "models"

# Save separately to protect the original model
MODEL_PATH = MODEL_FOLDER / "random_forest_synthetic_model.pkl"
FEATURE_PATH = MODEL_FOLDER / "synthetic_feature_columns.pkl"


def train_model():

    print("=" * 60)
    print("RIGHT ACCESS CHECK AI - SYNTHETIC MODEL TRAINING")
    print("=" * 60)

    # 1. Check dataset files
    if not FEATURE_DATASET.exists():
        print("ERROR: synthetic_features.csv not found.")
        return

    if not LABEL_DATASET.exists():
        print("ERROR: synthetic_labels.csv not found.")
        return

    # 2. Load datasets
    features_df = pd.read_csv(FEATURE_DATASET)
    labels_df = pd.read_csv(LABEL_DATASET)

    # 3. Merge template information with extracted features
    df = features_df.merge(
        labels_df[["synthetic_id", "template_title"]],
        left_on="test_id",
        right_on="synthetic_id",
        how="inner",
        validate="one_to_one"
    )

    if len(df) != len(features_df):
        print("ERROR: Some feature records could not be matched.")
        return

    # 4. Separate features and target
    X = df.drop(
        columns=[
            "test_id",
            "label",
            "synthetic_id",
            "template_title"
        ]
    )

    y = df["label"]
    groups = df["template_title"]

    print("\nDataset information:")
    print("Total records:", len(df))
    print("Total features:", X.shape[1])
    print("PASS records:", int((y == 0).sum()))
    print("FAIL records:", int((y == 1).sum()))
    print("Template groups:", groups.nunique())

    # 5. Validate data
    if y.nunique() != 2:
        print("ERROR: Both PASS and FAIL classes are required.")
        return

    if X.isnull().any().any():
        print("ERROR: Missing feature values detected.")
        return

    if groups.nunique() < 2:
        print("ERROR: Not enough template groups.")
        return

    # 6. Split by template group
    splitter = GroupShuffleSplit(
        n_splits=100,
        test_size=0.20,
        random_state=42
    )

    selected_split = None

    for train_index, test_index in splitter.split(X, y, groups):
        y_train = y.iloc[train_index]
        y_test = y.iloc[test_index]

        if y_train.nunique() == 2 and y_test.nunique() == 2:
            selected_split = (train_index, test_index)
            break

    if selected_split is None:
        print("ERROR: Could not create a valid grouped split.")
        print("Check the number of template categories and labels.")
        return

    train_index, test_index = selected_split

    X_train = X.iloc[train_index]
    X_test = X.iloc[test_index]

    y_train = y.iloc[train_index]
    y_test = y.iloc[test_index]

    print("\nTraining records:", len(X_train))
    print("Testing records:", len(X_test))

    print("\nTraining template groups:")
    print(sorted(groups.iloc[train_index].unique()))

    print("\nTesting template groups:")
    print(sorted(groups.iloc[test_index].unique()))

    # 7. Create Random Forest model
    model = RandomForestClassifier(
        n_estimators=100,
        max_depth=6,
        min_samples_leaf=2,
        class_weight="balanced",
        random_state=42
    )

    # 8. Train model
    print("\nTraining Random Forest model...")

    model.fit(X_train, y_train)

    # 9. Predict test records
    predictions = model.predict(X_test)

    # 10. Evaluate model
    accuracy = accuracy_score(y_test, predictions)
    precision = precision_score(y_test, predictions, zero_division=0)
    recall = recall_score(y_test, predictions, zero_division=0)
    f1 = f1_score(y_test, predictions, zero_division=0)

    print("\n" + "=" * 60)
    print("MODEL EVALUATION RESULTS")
    print("=" * 60)

    print(f"Accuracy:  {accuracy * 100:.2f}%")
    print(f"Precision: {precision * 100:.2f}%")
    print(f"Recall:    {recall * 100:.2f}%")
    print(f"F1-score:  {f1 * 100:.2f}%")

    print("\nClassification Report:")

    print(
        classification_report(
            y_test,
            predictions,
            labels=[0, 1],
            target_names=["PASS", "FAIL"],
            zero_division=0
        )
    )

    print("Confusion Matrix:")
    print(
        confusion_matrix(
            y_test,
            predictions,
            labels=[0, 1]
        )
    )

    # 11. Save the trained model
    MODEL_FOLDER.mkdir(parents=True, exist_ok=True)

    joblib.dump(model, MODEL_PATH)
    joblib.dump(list(X.columns), FEATURE_PATH)

    print("\n" + "=" * 60)
    print("MODEL TRAINING COMPLETED")
    print("=" * 60)

    print("Model saved:", MODEL_PATH)
    print("Features saved:", FEATURE_PATH)

    print("\nIMPORTANT:")
    print("This evaluation uses synthetic webpages.")
    print("Template-based splitting reduces similarity leakage,")
    print("but results do not establish real-world performance.")


if __name__ == "__main__":
    train_model()
