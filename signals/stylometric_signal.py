"""
Signal 2: Stylometric Heuristics
Pure Python stdlib — no external dependencies.

What it measures:
  Three surface-level statistical properties that differ between human
  and AI writing. AI text tends toward uniformity and formal vocabulary;
  human writing is messier and uses simpler, shorter words.

Metrics:
  1. Sentence length variance   (weight 0.40)
     — std dev of word count per sentence
     — Low variance → AI-like uniformity

  2. Average word length        (weight 0.35)
     — mean character count per word
     — Longer words → AI-like formal/elevated vocabulary
     — Works well on short texts (unlike TTR which requires 200+ words)
     — Calibration: 3.5 chars (casual) → 7.0 chars (formal)

  3. Punctuation variance       (weight 0.25)
     — std dev of punctuation marks per sentence
     — Low variance → AI-like uniform sentence structure

Note on TTR (Type-Token Ratio): TTR was the original spec metric but is
unreliable on texts under ~200 words because any short text naturally has
TTR > 0.80 regardless of AI vs human authorship. Average word length is a
more stable proxy for vocabulary register and works across text lengths.
This substitution is documented in planning.md edge cases.

Output: { "score": float 0–1, "metrics": dict }
  score → 1.0 means highly AI-like surface statistics
  score → 0.0 means highly human-like surface statistics
"""

import re
import math
import string


# ---------------------------------------------------------------------------
# Tokenisation helpers
# ---------------------------------------------------------------------------

def _split_sentences(text: str) -> list[str]:
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    return [s.strip() for s in sentences if s.strip()]


def _word_count(sentence: str) -> int:
    return len(sentence.split())


def _punct_count(sentence: str) -> int:
    return sum(1 for ch in sentence if ch in string.punctuation)


def _std_dev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


# ---------------------------------------------------------------------------
# Individual metric scorers — each returns float in [0, 1]
# where 1.0 = highly AI-like, 0.0 = highly human-like
# ---------------------------------------------------------------------------

def _sentence_length_variance_score(sentences: list[str]) -> float:
    """
    Low std dev in sentence length → AI-like (score near 1).
    High std dev → human-like (score near 0).

    Calibration: std_dev=0 → 1.0, std_dev=12 → 0.0, clamped.
    """
    if len(sentences) < 2:
        return 0.5  # not enough sentences — return neutral
    lengths = [_word_count(s) for s in sentences]
    std = _std_dev(lengths)
    return round(max(0.0, 1.0 - (std / 12.0)), 4)


def _avg_word_length_score(words: list[str]) -> float:
    """
    Longer average word length → AI-like (formal vocabulary, score near 1).
    Shorter average word length → human-like (casual writing, score near 0).

    Replaces TTR, which is unreliable on texts under ~200 words.

    Calibration:
      avg_len = 3.5 chars → score = 0.0  (very casual)
      avg_len = 7.0 chars → score = 1.0  (very formal / AI-like)
      Linear, clamped to [0, 1].
    """
    if len(words) < 5:
        return 0.5
    avg_len = sum(len(w) for w in words) / len(words)
    score = (avg_len - 3.5) / 3.5
    return round(max(0.0, min(1.0, score)), 4)


def _punctuation_variance_score(sentences: list[str]) -> float:
    """
    Low variance in punctuation per sentence → AI-like (score near 1).
    High variance → human-like (score near 0).

    Calibration: std_dev=0 → 1.0, std_dev=2.5 → 0.0, clamped.
    """
    if len(sentences) < 2:
        return 0.5
    counts = [_punct_count(s) for s in sentences]
    std = _std_dev(counts)
    return round(max(0.0, 1.0 - (std / 2.5)), 4)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def stylometric_signal(text: str) -> dict:
    """
    Signal 2: Stylometric heuristic analysis.

    Args:
        text: The content to analyze.

    Returns:
        {
            "score": float,    # 0.0 (human) to 1.0 (AI)
            "metrics": {
                "sentence_length_variance_score": float,
                "avg_word_length_score": float,
                "punctuation_variance_score": float,
                "sentence_count": int,
                "avg_sentence_length": float,
                "avg_word_length": float,
            }
        }
    """
    sentences = _split_sentences(text)
    words     = re.findall(r"\b\w+\b", text.lower())

    slv_score  = _sentence_length_variance_score(sentences)
    awl_score  = _avg_word_length_score(words)
    punct_score = _punctuation_variance_score(sentences)

    # Weighted combination (weights from planning.md, TTR → avg word length)
    combined = (
        0.40 * slv_score
        + 0.35 * awl_score
        + 0.25 * punct_score
    )
    combined = round(combined, 4)

    avg_word_len = round(sum(len(w) for w in words) / len(words), 2) if words else 0.0
    avg_sent_len = round(
        sum(_word_count(s) for s in sentences) / len(sentences), 2
    ) if sentences else 0.0

    return {
        "score": combined,
        "metrics": {
            "sentence_length_variance_score": slv_score,
            "avg_word_length_score":          awl_score,
            "punctuation_variance_score":     punct_score,
            "sentence_count":                 len(sentences),
            "avg_sentence_length":            avg_sent_len,
            "avg_word_length":                avg_word_len,
        },
    }