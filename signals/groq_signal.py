import os
import json
from groq import Groq

client = Groq(api_key=os.environ.get("GROQ_API_KEY"))

SYSTEM_PROMPT = """You are an expert forensic linguist specializing in distinguishing 
human-written text from AI-generated text. You analyze writing for naturalness of 
phrasing, sentence variety, idiomatic expression, tonal consistency, and stylistic 
quirks that are characteristic of human writing (deliberate imperfection, unexpected 
word choice, subjective asides, colloquialisms).

AI-generated text tends toward: balanced sentence structures, consistent formality, 
frictionless clarity, avoidance of awkward phrasing, and lack of genuine personality.

Human writing tends toward: unpredictable variation, tonal shifts, tangents, 
colloquialisms, structural choices that don't always optimize for readability.

You must respond with ONLY a valid JSON object. No preamble, no explanation outside 
the JSON. Your response must exactly match this structure:

{
  "score": <float between 0.0 and 1.0>,
  "rationale": "<one or two sentences explaining the key signal that drove your score>"
}

Where score represents the probability the text was AI-generated:
- 0.0 = almost certainly human-written
- 0.5 = genuinely uncertain
- 1.0 = almost certainly AI-generated

Be honest about uncertainty. Do not round to extremes unless the evidence is strong."""

USER_TEMPLATE = """Please assess the following text for likelihood of AI authorship.

TEXT:
\"\"\"
{text}
\"\"\"

Respond with only the JSON object."""


def groq_signal(text: str) -> dict:
    """
    Signal 1: Groq LLM assessment of AI authorship likelihood.

    Args:
        text: The content to analyze.

    Returns:
        {
            "score": float,      # 0.0 (human) to 1.0 (AI)
            "rationale": str     # brief explanation of the score
        }

    Raises:
        ValueError: If the model returns malformed JSON or a score outside [0, 1].
        Exception: On Groq API errors (network, auth, rate limit).
    """
    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": USER_TEMPLATE.format(text=text)},
        ],
        temperature=0.1,   # low temp for consistency; this is a classification task
        max_tokens=200,
    )

    raw = response.choices[0].message.content.strip()

    # Strip markdown code fences if the model wraps its JSON
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(
            line for line in lines
            if not line.startswith("```")
        ).strip()

    try:
        result = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"groq_signal: model returned non-JSON response: {raw!r}") from e

    # Validate schema
    if "score" not in result or "rationale" not in result:
        raise ValueError(
            f"groq_signal: response missing required keys. Got: {list(result.keys())}"
        )

    score = float(result["score"])
    if not (0.0 <= score <= 1.0):
        raise ValueError(
            f"groq_signal: score {score} is outside valid range [0.0, 1.0]"
        )

    return {
        "score": round(score, 4),
        "rationale": str(result["rationale"]),
    }