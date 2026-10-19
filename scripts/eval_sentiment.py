"""Run the full sentiment bake-off in a model-capable evaluation environment."""

import argparse
import importlib
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "ml"))

from reviewpulse_ml.eval.bakeoff import run_bakeoff, write_results
from reviewpulse_ml.eval.labels import load_labels
from reviewpulse_ml.sentiment.finetuned import FinetunedClassifier
from reviewpulse_ml.sentiment.hf_pretrained import HFPretrainedClassifier
from reviewpulse_ml.sentiment.llm import LLMClassifier
from reviewpulse_ml.sentiment.vader import VaderClassifier


def _client(factory_ref: str) -> Any:
    module_name, separator, function_name = factory_ref.partition(":")
    if not separator or not module_name or not function_name:
        raise ValueError("LLM factory must have module:function form")
    factory = getattr(importlib.import_module(module_name), function_name)
    client = factory()
    if not hasattr(client, "complete_json") or not hasattr(client, "total_cost_usd"):
        raise ValueError("LLM client needs complete_json and measured total_cost_usd")
    return client


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", type=Path, default=Path("eval/labels/to_label.csv"))
    parser.add_argument("--hf-ref", default=os.getenv("SENTIMENT_HF_REF"))
    parser.add_argument("--hf-version", default=os.getenv("SENTIMENT_HF_VERSION"))
    parser.add_argument("--finetuned-ref", default=os.getenv("SENTIMENT_FINETUNED_REF"))
    parser.add_argument("--finetuned-version", default=os.getenv("SENTIMENT_FINETUNED_VERSION"))
    parser.add_argument("--llm-client-factory", default=os.getenv("SENTIMENT_LLM_FACTORY"))
    parser.add_argument("--llm-version", default=os.getenv("SENTIMENT_LLM_VERSION"))
    parser.add_argument("--tenant-id", type=int, default=os.getenv("SENTIMENT_EVAL_TENANT_ID"))
    parser.add_argument("--allow-hub-download", action="store_true")
    args = parser.parse_args()
    required = ("hf_ref", "hf_version", "finetuned_ref", "finetuned_version",
                "llm_client_factory", "llm_version", "tenant_id")
    if any(not getattr(args, name) for name in required):
        parser.error("full evaluation needs model refs, versions, LLM factory, and tenant")
    rows = load_labels(args.labels)
    client = _client(args.llm_client_factory)
    before_cost = float(client.total_cost_usd)
    classifiers = [
        VaderClassifier(),
        HFPretrainedClassifier(args.hf_ref, version=args.hf_version,
                               local_files_only=not args.allow_hub_download),
        FinetunedClassifier(args.finetuned_ref, version=args.finetuned_version,
                            local_files_only=not args.allow_hub_download),
        LLMClassifier(client, tenant_id=args.tenant_id, version=args.llm_version),
    ]
    results = run_bakeoff(rows, classifiers)
    measured_cost = float(client.total_cost_usd) - before_cost
    if measured_cost < 0:
        raise ValueError("LLM client reported decreasing cumulative cost")
    llm_result = next(item for item in results["models"] if item["name"] == "llm")
    llm_result["cost_usd_per_1000_reviews"] = measured_cost * 1000 / len(rows)
    write_results(results, Path("eval/results/bakeoff.json"),
                  Path("eval/results/bakeoff.md"))
    print("Wrote measured sentiment bake-off results without review text")


if __name__ == "__main__":
    main()
