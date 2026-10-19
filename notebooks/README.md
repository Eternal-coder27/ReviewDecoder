# Remote sentiment fine-tuning

Use `finetune_distilbert.py` in a free Colab or Kaggle GPU runtime. This
repository intentionally does not run Transformers or download weights on the
owner's low-spec laptop.

1. Prepare **separate** training and validation CSVs with `redacted_text,label`
   columns. Labels must be `negative`, `neutral`, or `positive`. Use only data
   you are permitted to upload to the remote runtime, and manually inspect
   redaction before upload. Do not use the 300-row Phase 3 holdout for
   training or validation: it is reserved for the final independent bake-off.
2. Copy the script and the approved training CSVs to the remote runtime.
   Install the versions in the script's opening comment there. These versions
   are remote training requirements; the local `uv.lock` stays lightweight.
3. Run `python finetune_distilbert.py --train train.csv --validation validation.csv
   --output artifacts/distilbert-sentiment-v1`. Select a GPU runtime first.
4. Record the model artifact path or publish a private Hub artifact under your
   account. Do not commit weights. Configure `SENTIMENT_MODEL=finetuned`,
   `SENTIMENT_MODEL_REF=<artifact path or Hub ID>`, and
   `SENTIMENT_MODEL_VERSION=<immutable artifact version>` in the worker
   environment for evaluation or production selection.

Training and validation scores guide model development. Only the separate
human-labeled holdout is used for the final reported bake-off. The training
dataset source, license, split, class balance, and any weak labeling method
must be recorded before citing the result in an interview.
