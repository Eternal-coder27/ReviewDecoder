"""Run on a Colab/Kaggle GPU with separate, permitted redacted training data.

Install remotely: pip install 'transformers==4.57.1' 'datasets==4.4.1'
  'accelerate==1.11.0' 'torch==2.9.0' 'scikit-learn==1.7.2'
Run: python finetune_distilbert.py --train train.csv --validation validation.csv
  --output artifacts/distilbert-sentiment-v1
Never train on eval/labels/to_label.csv: that is the independent test holdout.
"""

import argparse
import csv
from pathlib import Path
from typing import Any

LABEL_TO_ID = {"negative": 0, "neutral": 1, "positive": 2}


def _read(path: Path) -> list[dict[str, Any]]:
    if "to_label" in path.name or "holdout" in path.name:
        raise ValueError("the Phase 3 holdout must not be used for training")
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not {"redacted_text", "label"}.issubset(reader.fieldnames):
            raise ValueError("training CSV needs redacted_text and label columns")
        rows = list(reader)
    if not rows or any(row["label"] not in LABEL_TO_ID or not row["redacted_text"].strip()
                       for row in rows):
        raise ValueError("training rows need nonempty redacted text and three-class labels")
    return [{"text": row["redacted_text"], "label": LABEL_TO_ID[row["label"]]}
            for row in rows]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--validation", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base-model", default="distilbert-base-uncased")
    args = parser.parse_args()
    if args.train.resolve() == args.validation.resolve():
        raise ValueError("train and validation files must be separate")
    train_rows, validation_rows = _read(args.train), _read(args.validation)

    import numpy as np
    from datasets import Dataset
    from sklearn.metrics import accuracy_score, f1_score
    from transformers import (
        AutoModelForSequenceClassification,
        AutoTokenizer,
        Trainer,
        TrainingArguments,
    )

    tokenizer = AutoTokenizer.from_pretrained(args.base_model)
    train_set = Dataset.from_list(train_rows).map(
        lambda batch: tokenizer(batch["text"], truncation=True), batched=True,
    )
    validation_set = Dataset.from_list(validation_rows).map(
        lambda batch: tokenizer(batch["text"], truncation=True), batched=True,
    )
    model = AutoModelForSequenceClassification.from_pretrained(
        args.base_model, num_labels=3,
        id2label={value: key for key, value in LABEL_TO_ID.items()},
        label2id=LABEL_TO_ID,
    )

    def metrics(prediction: Any) -> dict[str, float]:
        predicted = np.argmax(prediction.predictions, axis=1)
        return {
            "accuracy": float(accuracy_score(prediction.label_ids, predicted)),
            "macro_f1": float(f1_score(prediction.label_ids, predicted, average="macro")),
        }

    options = TrainingArguments(
        output_dir=str(args.output), eval_strategy="epoch", save_strategy="epoch",
        load_best_model_at_end=True, metric_for_best_model="eval_macro_f1",
        greater_is_better=True, num_train_epochs=3, per_device_train_batch_size=16,
        per_device_eval_batch_size=32, report_to="none", seed=2026,
    )
    trainer = Trainer(model=model, args=options, train_dataset=train_set,
                      eval_dataset=validation_set, processing_class=tokenizer,
                      compute_metrics=metrics)
    trainer.train()
    trainer.save_model(str(args.output))
    tokenizer.save_pretrained(str(args.output))
    print(f"Saved model artifact to {args.output}")


if __name__ == "__main__":
    main()
