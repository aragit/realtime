"""Real CPU offline classifier for pharmaceutical Tamin drug classification.

Provides TF-IDF + LogisticRegression with calibrated probabilities for grey-zone classification.
Never claims keyword_fallback is a trained statistical classifier.
Supports optional GPU flag that no-ops gracefully if no CUDA GPU available.
"""

from .classifier import TfIdfLogisticClassifier  # type: ignore