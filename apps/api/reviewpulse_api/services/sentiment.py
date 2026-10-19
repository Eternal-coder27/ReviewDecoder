"""Construct the explicitly configured classifier for tenant processing."""

from reviewpulse_api.core.config import Settings
from reviewpulse_ml.interfaces import LLMClient, SentimentClassifier
from reviewpulse_ml.sentiment.finetuned import FinetunedClassifier
from reviewpulse_ml.sentiment.hf_pretrained import HFPretrainedClassifier
from reviewpulse_ml.sentiment.llm import LLMClassifier
from reviewpulse_ml.sentiment.vader import VaderClassifier


def production_classifier(settings: Settings, *, tenant_id: int,
                          llm_client: LLMClient | None = None) -> SentimentClassifier:
    """VADER is a provisional offline baseline until the real bake-off chooses a model."""
    threshold = settings.sentiment_confidence_threshold
    if settings.sentiment_model == "vader":
        return VaderClassifier(threshold=threshold)
    if not settings.sentiment_model_version:
        raise ValueError("configured sentiment model needs a version")
    if settings.sentiment_model == "llm":
        if llm_client is None:
            raise ValueError("LLM sentiment needs a budgeted LLMClient")
        return LLMClassifier(llm_client, tenant_id=tenant_id,
                             version=settings.sentiment_model_version, threshold=threshold)
    if not settings.sentiment_model_ref:
        raise ValueError("configured sentiment model needs a model reference")
    if settings.sentiment_model == "hf_pretrained":
        return HFPretrainedClassifier(settings.sentiment_model_ref,
                                      version=settings.sentiment_model_version,
                                      threshold=threshold)
    return FinetunedClassifier(settings.sentiment_model_ref,
                               version=settings.sentiment_model_version, threshold=threshold)
