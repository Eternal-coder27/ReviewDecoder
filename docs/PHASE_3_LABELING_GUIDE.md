# Phase 3 sentiment labeling guide

The private `eval/labels/to_label.csv` sheet contains 300 locally sampled reviews:
60 from each star rating. Star ratings balance the sample; **they are not sentiment
labels**. The text in the sheet has passed through our local redactor, but that
redactor can miss names or other private details. Keep the sheet on your laptop.
It is Git-ignored and must not be uploaded to GitHub or an online spreadsheet.
The generator refuses to overwrite an existing sheet, protecting your labels.

An AI-assisted first pass now appears in `ai_suggestion`. These are draft
opinions, **not human labels or ground truth**. `ai_review_priority=yes` marks
mixed or ambiguous reviews that deserve extra attention. The original sheet
is backed up locally under ignored `eval/data/`. All `label_a`, `label_b`, and
`final_label` cells remain empty until people fill them. Hide the star rating
and AI suggestion while making an independent judgment when practical; do
not simply copy the suggestion without reading the review.

## Fill the sheet

1. Make a backup of `to_label.csv` outside the repository or copy it to
   `eval/labels/holdout.csv` before editing. Both names are Git-ignored.
2. Read `redacted_text` and enter exactly `positive`, `neutral`,
   or `negative` in lowercase. Label the **meaning of the words**, even when
   the star rating or AI suggestion seems inconsistent. Do this for all 300 rows.
3. For the 100 rows where `needs_second_label` is `yes`, have a second person
   fill `label_b` independently, without seeing `label_a`, `ai_suggestion`,
   or the rating if possible. If no second person is available, make a second pass yourself
   after a break without referring to your first labels. Record this limitation
   when reporting agreement.
4. Fill `final_label` for every row. If the first and second labels agree,
   copy their label. If they disagree, read the review again, resolve the
   disagreement, and record the decided label. For single-labeled rows,
   copy `label_a`.
5. Do not edit `review_id`, `rating`, `redacted_text`, or
   `needs_second_label`. Save as CSV, UTF-8. Keep exactly 300 rows.

## Decision rules

| Label | Use it when | Short fictional example |
|---|---|---|
| `positive` | The main opinion praises the app or expresses satisfaction. | “The update fixed my login issue. Works well now.” |
| `negative` | The main opinion complains, reports a problem, or expresses dissatisfaction. | “Crashes every time I open settings.” |
| `neutral` | It is factual, a question without clear emotion, or the positive and negative parts balance. | “Installed version 4.2 yesterday.” |

For a mixed review, label the **dominant overall opinion**. “Useful app, but
payments fail every time” is negative because the complaint dominates.
“The old bug annoyed me, but the fix is excellent” is positive. If neither
side dominates, use neutral. Feature requests with clear dissatisfaction are
negative; plain requests or questions are neutral. Do not infer sentiment
from punctuation, emojis, or star rating alone. If text is too ambiguous,
use neutral and note the ambiguity separately for discussion.

## After labeling

Run the local validator and agreement report:

```powershell
uv run --offline python scripts/check_labels.py eval/labels/to_label.csv
```

It reports counts and Cohen's kappa only, without printing review text.
Kappa measures agreement between the two independent labels on the 100
flagged rows; it does not prove the labels are objectively correct. The
bake-off can run only after every final label is filled. Do not run the
model-backed evaluation on this low-spec laptop; we will use an environment
with the chosen models and explicit permission for any external LLM calls.
