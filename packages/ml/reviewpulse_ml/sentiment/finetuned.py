"""Fine-tuned artifact loader sharing the Hugging Face inference contract."""

from collections.abc import Mapping

from reviewpulse_ml.sentiment.hf_pretrained import HFPretrainedClassifier, Predictor


class FinetunedClassifier(HFPretrainedClassifier):
    name = "finetuned"

    def __init__(
        self, model_ref: str, *, version: str, threshold: float = 0.5,
        label_map: Mapping[str, str] | None = None,
        local_files_only: bool = True, predictor: Predictor | None = None,
    ) -> None:
        super().__init__(
            model_ref, version=version, threshold=threshold,
            label_map=label_map, local_files_only=local_files_only, predictor=predictor,
        )
