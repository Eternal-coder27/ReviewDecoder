"""Small lexicon baseline; VADER ratios are not calibrated probabilities."""

from collections.abc import Sequence

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from reviewpulse_ml.interfaces import SentimentResult
from reviewpulse_ml.sentiment.common import result


class VaderClassifier:
    name = "vader"
    version = "vaderSentiment-3.3.2"

    def __init__(self, *, threshold: float = 0.5) -> None:
        self.threshold = threshold
        self.analyzer = SentimentIntensityAnalyzer()

    def predict(self, texts: Sequence[str]) -> list[SentimentResult]:
        predictions: list[SentimentResult] = []
        for text in texts:
            scores = self.analyzer.polarity_scores(text)
            compound = scores["compound"]
            if compound >= 0.05:
                label = "positive"
            elif compound <= -0.05:
                label = "negative"
            else:
                label = "neutral"
            ratio = scores[{"positive": "pos", "negative": "neg", "neutral": "neu"}[label]]
            predictions.append(result(label, ratio, self.version, self.threshold))
        return predictions
