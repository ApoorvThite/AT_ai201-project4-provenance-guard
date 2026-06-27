"""
Confidence scoring: combines Signal 1 (Groq) and Signal 2 (Stylometrics)
into a single calibrated confidence score, then maps it to a classification.

From planning.md:
  Combined confidence = 0.60 × Signal 1 (Groq) + 0.40 × Signal 2 (Stylometrics)

  Thresholds:
    0.00 – 0.39  →  "human"      (high-confidence human)
    0.40 – 0.85  →  "uncertain"  (intentionally wide — bias against false positives)
    0.86 – 1.00  →  "ai"         (high-confidence AI)

Design rationale:
  Groq carries 60% weight because it captures semantic/stylistic patterns
  that stylometrics cannot. Stylometrics is a useful corroborating signal
  but is easier to fool and prone to false positives on minimalist writing.

  The uncertain band (0.40–0.85) is intentionally wide. A false positive
  — labeling human work as AI — causes direct reputational harm. The system
  requires strong evidence (both signals firing high) before crossing into
  the "ai" band.
"""


def combine_signals(groq_score: float, stylometric_score: float) -> float:
    """
    Weighted average of both signals into a single confidence score.

    Args:
        groq_score:         float 0–1 from Signal 1 (Groq LLM)
        stylometric_score:  float 0–1 from Signal 2 (Stylometrics)

    Returns:
        float 0–1: combined confidence that content is AI-generated
    """
    if not (0.0 <= groq_score <= 1.0):
        raise ValueError(f"groq_score {groq_score} out of range [0, 1]")
    if not (0.0 <= stylometric_score <= 1.0):
        raise ValueError(f"stylometric_score {stylometric_score} out of range [0, 1]")

    combined = 0.60 * groq_score + 0.40 * stylometric_score
    return round(combined, 4)


def classify(confidence: float) -> str:
    """
    Map a combined confidence score to a classification label.

    Thresholds (from planning.md):
      < 0.40  →  "human"
      0.40 – 0.85  →  "uncertain"
      > 0.85  →  "ai"

    Args:
        confidence: float 0–1 from combine_signals()

    Returns:
        "human" | "uncertain" | "ai"
    """
    if confidence < 0.40:
        return "human"
    elif confidence <= 0.85:
        return "uncertain"
    else:
        return "ai"