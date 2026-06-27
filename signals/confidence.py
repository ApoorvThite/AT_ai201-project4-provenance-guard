def combine_signals(groq_score: float, stylometric_score: float) -> float:
    if not (0.0 <= groq_score <= 1.0):
        raise ValueError(f"groq_score {groq_score} out of range [0, 1]")
    if not (0.0 <= stylometric_score <= 1.0):
        raise ValueError(f"stylometric_score {stylometric_score} out of range [0, 1]")
    combined = 0.60 * groq_score + 0.40 * stylometric_score
    return round(combined, 4)


def classify(confidence: float) -> str:
    if confidence < 0.40:
        return "human"
    elif confidence <= 0.85:
        return "uncertain"
    else:
        return "ai"
