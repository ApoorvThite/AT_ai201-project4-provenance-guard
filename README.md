# Provenance Guard

A backend API system for creative platforms to classify whether submitted text content is AI-generated or human-written. The system returns a confidence score (not a binary verdict), displays a plain-language transparency label to readers, and gives creators a path to appeal a classification they believe is wrong.

---

## Table of Contents

1. [Setup](#setup)
2. [API Reference](#api-reference)
3. [Architecture](#architecture)
4. [Detection Signals](#detection-signals)
5. [Confidence Scoring](#confidence-scoring)
6. [Transparency Labels](#transparency-labels)
7. [Appeals Workflow](#appeals-workflow)
8. [Rate Limiting](#rate-limiting)
9. [Audit Log](#audit-log)
10. [Known Limitations](#known-limitations)
11. [Spec Reflection](#spec-reflection)
12. [AI Usage](#ai-usage)

---

## Setup

```bash
git clone <repo-url>
cd provenance-guard
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # add your GROQ_API_KEY
python app.py
```

**Requirements:** Python 3.11+, a free [Groq](https://console.groq.com) account for the API key.

> **macOS note:** Port 5000 is used by AirPlay Receiver on macOS Monterey+. The app runs on port 5001 by default. If you change this, update all curl commands accordingly.

**Environment variables:**

| Variable | Required | Description |
|---|---|---|
| `GROQ_API_KEY` | Yes | Groq API key for Signal 1 (llama-3.3-70b-versatile) |
| `DB_PATH` | No | Path for SQLite audit log (default: `audit.db`) |

---

## API Reference

### `POST /submit`

Accepts a piece of text for attribution analysis.

**Request:**
```json
{
  "creator_id": "string (required)",
  "text":       "string (required)"
}
```

**Response:**
```json
{
  "content_id":    "1bf7a7a0-e690-4b3d-b8f0-7a1c9aa06222",
  "creator_id":    "test-user-1",
  "attribution":   "human",
  "confidence":    0.383,
  "label_text":    "✅ Appears Human-Written\n\nOur analysis suggests this work was written by a person (confidence score: 62% AI likelihood). Automated detection is imperfect — this label reflects our best assessment, not a guarantee.",
  "label_variant": "high_confidence_human",
  "signal_scores": {
    "groq":               0.2,
    "groq_rationale":     "The text exhibits a poetic and descriptive style, with a focus on sensory details and a relaxed, conversational tone, which is more characteristic of human writing...",
    "stylometric":        0.6575,
    "stylometric_detail": {
      "sentence_length_variance_score": 0.9583,
      "avg_word_length_score":          0.2118,
      "punctuation_variance_score":     0.8,
      "sentence_count":                 2,
      "avg_sentence_length":            14.5,
      "avg_word_length":                4.24
    }
  },
  "status": "classified"
}
```

---

### `POST /appeal`

Lets a creator contest a classification.

**Request:**
```json
{
  "content_id":        "1bf7a7a0-e690-4b3d-b8f0-7a1c9aa06222",
  "creator_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical.",
  "creator_id":        "test-user-1"
}
```

**Response:**
```json
{
  "appeal_id":  "a3b66ab7-582e-4af7-b7f2-6dbbf4392ebf",
  "content_id": "1bf7a7a0-e690-4b3d-b8f0-7a1c9aa06222",
  "status":     "under_review",
  "message":    "Your appeal has been received and is under review."
}
```

---

### `GET /log`

Returns structured audit log entries, most recent first.

**Query params:** `?content_id=<id>` (optional filter)

```bash
curl http://localhost:5001/log | python -m json.tool
curl http://localhost:5001/log?content_id=1bf7a7a0-e690-4b3d-b8f0-7a1c9aa06222 | python -m json.tool
```

---

### `GET /health`

```json
{"status": "ok"}
```

---

## Architecture

A submitted piece of text travels through five components before a response is returned:

```
POST /submit
  { creator_id, text }
        |
        v
+-------------------+
|  Signal 1: Groq   |  llama-3.3-70b-versatile
|  llama-3.3-70b    |  Returns: { score: 0–1, rationale: string }
+-------------------+
        |
        v
+----------------------------+
|  Signal 2: Stylometrics    |  Pure Python stdlib, no external deps
|  sentence length variance  |  Returns: { score: 0–1, metrics: dict }
|  avg word length           |
|  punctuation variance      |
+----------------------------+
        |
        v
+---------------------------+
|  Confidence Scorer        |  0.60 × S1 + 0.40 × S2
+---------------------------+
        |
        v
+---------------------------+
|  Label Generator          |  Maps score → one of 3 verbatim label variants
+---------------------------+
        |
        v
+---------------------------+
|  Audit Logger (SQLite)    |  Writes all fields before response is sent
+---------------------------+
        |
        v
  JSON response

APPEAL FLOW

POST /appeal
  { content_id, creator_reasoning }
        |
        v
  Validate content_id exists in audit log
        |
        v
  Write appeal entry to audit log
  Flip original submission status → "under_review"
        |
        v
  { appeal_id, status: "under_review", message }
```

**File structure:**

```
provenance-guard/
├── app.py                     # Flask routes, rate limiting, request handling
├── db.py                      # SQLite audit log (init, write, read)
├── signals/
│   ├── __init__.py
│   ├── groq_signal.py         # Signal 1: Groq LLM
│   ├── stylometric_signal.py  # Signal 2: surface heuristics
│   ├── confidence.py          # combine_signals() + classify()
│   └── labels.py              # generate_label() → verbatim text
├── requirements.txt
└── .env.example
```

---

## Detection Signals

### Signal 1: Groq LLM (llama-3.3-70b-versatile)

**What it measures:** Holistic linguistic quality — naturalness of phrasing, sentence variety, idiomatic expression, tonal consistency, and stylistic quirks characteristic of human writing (deliberate imperfection, unexpected word choice, colloquialisms, subjective asides).

**Why this differs between human and AI writing:** AI-generated text tends toward balanced sentence structures, consistent formality, frictionless clarity, and a lack of genuine personality. Human writing introduces unpredictable variation: tangents, tonal shifts, structural choices that don't optimize for readability. A language model can often pattern-match against another model's output because it shares the same training distribution biases.

**What it can't capture:** Highly polished human writing (professional editors, academic writers) can score high. The model may be biased toward flagging text that resembles a *different* AI model's style rather than AI text in general. Deliberate paraphrasing or humanizing edits applied post-generation can fool it.

**Output:** `{ "score": float 0–1, "rationale": string }` — the score represents estimated probability of AI authorship; the rationale is a 1–2 sentence explanation from the model.

---

### Signal 2: Stylometric Heuristics (Pure Python)

**What it measures:** Three surface-level statistical properties:

| Metric | Weight | What it captures |
|---|---|---|
| Sentence length variance | 0.40 | Std dev of word count per sentence. Low variance = AI-like uniformity. |
| Average word length | 0.35 | Mean character count per word. Longer words = more formal/AI vocabulary. |
| Punctuation variance | 0.25 | Std dev of punctuation per sentence. Low variance = AI-like structure. |

**Why this differs between human and AI writing:** AI-generated text exhibits low variance across all three metrics — sentences are similar in length, vocabulary stays in a consistent register, paragraphs are structurally balanced. Human writing is messier: one short punchy sentence followed by a sprawling one, casual words mixed with technical ones, punctuation used expressively rather than consistently.

**Why average word length instead of type-token ratio:** The original spec called for type-token ratio (TTR). During M4 testing, all four test inputs returned TTR > 0.87 regardless of authorship because the texts were under 100 words — at short lengths, virtually every word is unique, so TTR measures text length rather than vocabulary richness. Average word length is a more stable proxy at any text length: casual human text averaged 4.25 chars/word vs. 6.23 chars/word for formal AI-like text in testing.

**What it can't capture:** This signal measures surface statistics only — it cannot detect semantic AI patterns. Simple or minimalist human writing (minimalist poetry, non-native English writers, children's content) will produce low variance on all three metrics and score as AI-like.

**Output:** `{ "score": float 0–1, "metrics": dict }` — score near 1.0 means highly AI-like surface statistics.

---

## Confidence Scoring

**Formula:** `confidence = 0.60 × groq_score + 0.40 × stylometric_score`

Groq carries 60% weight because it captures semantic and stylistic patterns that surface statistics cannot. Stylometrics corroborates but is easier to fool.

**Thresholds:**

| Confidence range | Classification | Label variant |
|---|---|---|
| 0.00 – 0.39 | `human` | high_confidence_human |
| 0.40 – 0.85 | `uncertain` | uncertain |
| 0.86 – 1.00 | `ai` | high_confidence_ai |

**The uncertain band is intentionally wide.** A false positive — labeling a human creator's work as AI-generated — causes direct reputational harm. A false negative is a product quality problem. The thresholds reflect that asymmetry: the system requires strong agreement from both signals before crossing into the `ai` band.

**What 0.5 means to this system:** Genuine uncertainty. The system could not distinguish between human and AI authorship. The label communicates that honestly rather than forcing a verdict.

### Real example submissions from live testing

**Lower-confidence case — human writing (actual live result):**
```
Text: "The sun dipped below the horizon, painting the sky in hues of amber
and rose. I sat on the porch, coffee in hand, watching the neighborhood
slowly go quiet."

groq_score:         0.20
groq_rationale:     "The text exhibits a poetic and descriptive style, with
                    a focus on sensory details and a relaxed, conversational
                    tone, which is more characteristic of human writing..."
stylometric_score:  0.6575
  sentence_length_variance_score: 0.9583  (only 2 sentences — limited data)
  avg_word_length_score:          0.2118  (avg 4.24 chars — casual vocabulary)
  punctuation_variance_score:     0.8000

combined:           0.60 × 0.20 + 0.40 × 0.6575 = 0.383  → human
```

**Higher-confidence case — AI-like writing (from M4 testing):**
```
Text: "Artificial intelligence represents a transformative paradigm shift
in modern society. It is important to note that while the benefits of AI
are numerous, it is equally essential to consider the ethical implications.
Furthermore, stakeholders across various sectors must collaborate to ensure
responsible deployment."

groq_score:         0.88
stylometric_score:  0.6949
  avg_word_length:  6.23 chars  (elevated formal vocabulary)

combined:           0.60 × 0.88 + 0.40 × 0.6949 = 0.806  → uncertain
```

The combined scores differ by 0.423 across these two inputs — meaningful variation, not clustering near 0.5. The AI-like text lands in `uncertain` rather than `ai` because the system requires confidence above 0.85 before making a high-confidence AI claim. This is intentional.

---

## Transparency Labels

All three variants written out verbatim. The `{confidence_pct}` placeholder is filled at render time.

### Variant 1: High-Confidence AI (`confidence > 0.85`)

```
⚠️ AI-Generated Content Likely

Our analysis suggests this work was probably generated by an AI writing tool
(confidence: {confidence_pct}%). This assessment is based on automated signals
and may not be accurate.

If you're the creator and believe this is wrong, you can submit an appeal below.
```

### Variant 2: Uncertain (`confidence 0.40–0.85`)

```
🔍 Authorship Uncertain

We weren't able to confidently determine whether this work was written by a
person or generated by AI (confidence score: {confidence_pct}%). Our signals
gave mixed results.

If you're the creator, you can provide more context by submitting an appeal.
```

### Variant 3: High-Confidence Human (`confidence < 0.40`)

```
✅ Appears Human-Written

Our analysis suggests this work was written by a person
(confidence score: {confidence_pct}% AI likelihood). Automated detection
is imperfect — this label reflects our best assessment, not a guarantee.
```

**Confidence percentage formatting:**
- AI label → `round(confidence * 100)` e.g. 0.91 → "91%"
- Human label → `round((1 - confidence) * 100)` e.g. 0.383 → "62% AI likelihood"
- Uncertain → `round(confidence * 100)` shows AI-likelihood for context

All three variants are reachable in the running system and confirmed during M5 testing.

---

## Appeals Workflow

### How it works

1. Creator calls `POST /appeal` with `content_id` and `creator_reasoning`
2. System validates `content_id` exists in the audit log
3. New audit log entry of type `"appeal"` is written with the creator's reasoning
4. Original submission's status flips from `"classified"` to `"under_review"` in the same DB transaction
5. Response returns `appeal_id` and status confirmation

No automated re-classification is triggered. The appeal and original decision are both visible via `GET /log?content_id=<id>`.

### Live test

```bash
# Submit content first
curl -s -X POST http://localhost:5001/submit \
  -H "Content-Type: application/json" \
  -d '{"text": "The sun dipped below the horizon...", "creator_id": "test-user-1"}' \
  | python -m json.tool

# File an appeal with the returned content_id
curl -s -X POST http://localhost:5001/appeal \
  -H "Content-Type: application/json" \
  -d '{
    "content_id": "1bf7a7a0-e690-4b3d-b8f0-7a1c9aa06222",
    "creator_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical."
  }' | python -m json.tool
```

**Appeal response (actual live result):**
```json
{
    "appeal_id": "a3b66ab7-582e-4af7-b7f2-6dbbf4392ebf",
    "content_id": "1bf7a7a0-e690-4b3d-b8f0-7a1c9aa06222",
    "message": "Your appeal has been received and is under review.",
    "status": "under_review"
}
```

---

## Rate Limiting

Applied to `POST /submit` only. Implemented with Flask-Limiter 3.x using in-memory storage.

| Window | Limit | Reasoning |
|---|---|---|
| Per IP, per minute | 5 requests | A legitimate creator submitting their own work wouldn't exceed 5 pieces per minute. Provides headroom for retries without enabling bulk automated submission. |
| Per IP, per hour | 30 requests | A realistic upper bound for a single creator in an active session. Beyond 30/hour the traffic pattern looks automated. |

**Why these numbers:** A writing platform's primary use case is individual creators submitting single pieces — a poem, a blog post, a short story. Submission cadence should be measured in minutes per piece, not seconds. Rate limiting here is about friction and detection, not total prevention: a determined adversary can route around per-IP limits by spreading across IPs. What it stops is naive bulk flooding from a single client.

**Live rate limit test — 7 rapid requests against the 5/minute limit:**

```
200
200
200
200
200
429
429
```

When the limit is exceeded, the endpoint returns:
```json
{
  "error": "Rate limit exceeded",
  "message": "Too many submissions. Please wait before submitting again.",
  "retry_after": "..."
}
```

---

## Audit Log

Every attribution decision and appeal is written to SQLite (`audit.db`) before the response is returned. No `print()` statements — structured records only, queryable via `GET /log`.

### Schema

| Field | Type | Description |
|---|---|---|
| `entry_id` | TEXT | UUID for this log entry |
| `type` | TEXT | `"submission"` or `"appeal"` |
| `content_id` | TEXT | UUID for the submitted content |
| `creator_id` | TEXT | From request |
| `timestamp` | TEXT | ISO 8601 UTC |
| `attribution` | TEXT | `"ai"` \| `"human"` \| `"uncertain"` |
| `confidence` | REAL | Combined score 0–1 |
| `llm_score` | REAL | Signal 1 (Groq) output |
| `stylometric_score` | REAL | Signal 2 output |
| `label_variant` | TEXT | Which label was shown |
| `status` | TEXT | `"classified"` or `"under_review"` |
| `appeal_reason` | TEXT | Populated on appeal entries |

### Live log entries (actual output from `GET /log`)

```json
{
    "entries": [
        {
            "appeal_reason": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical.",
            "attribution": null,
            "confidence": null,
            "content_id": "1bf7a7a0-e690-4b3d-b8f0-7a1c9aa06222",
            "creator_id": "anonymous",
            "entry_id": "6c14b557-28cc-46c5-9658-94449d4be80c",
            "id": 2,
            "label_variant": null,
            "llm_score": null,
            "status": "under_review",
            "stylometric_score": null,
            "timestamp": "2026-06-27T00:20:52.923520+00:00",
            "type": "appeal"
        },
        {
            "appeal_reason": null,
            "attribution": "human",
            "confidence": 0.383,
            "content_id": "1bf7a7a0-e690-4b3d-b8f0-7a1c9aa06222",
            "creator_id": "test-user-1",
            "entry_id": "ec2b34aa-1652-410b-b1d5-ff41ccd1f57e",
            "id": 1,
            "label_variant": "high_confidence_human",
            "llm_score": 0.2,
            "status": "under_review",
            "stylometric_score": 0.6575,
            "timestamp": "2026-06-27T00:19:57.451972+00:00",
            "type": "submission"
        }
    ]
}
```

Both entries share the same `content_id`. The submission's status flipped from `"classified"` to `"under_review"` when the appeal was filed. The appeal entry stores the creator's reasoning alongside the original signal scores.

---

## Known Limitations

### Minimalist and repetitive poetry will produce false positives

A short poem that uses anaphora (deliberate repetition), simple vocabulary, and consistent short lines will score high on the stylometric signal. All three metrics — sentence length variance, avg word length, punctuation variance — will read as uniform and simple, which is exactly what the signal treats as AI-like. The Groq signal may or may not catch the poetic intent.

This limitation is tied directly to Signal 2's design: surface statistics cannot distinguish between simplicity-as-style-choice and simplicity-as-AI-uniformity. The wide uncertain band (0.40–0.85) is the primary mitigation, but the poem will frequently land in `uncertain` rather than `human`, which is still wrong and still creates friction for the creator.

### Non-native English writing scores similarly to AI text

A human writer using limited English vocabulary, short consistent sentences, and minimal punctuation will produce low variance across all stylometric metrics. Groq may also flag it because it lacks idiomatic complexity. The combined score can easily land in the uncertain band even for clearly human-written content. This is an equity concern — the system is systematically more likely to question the authorship of writing from non-native English speakers.

The test submission used in this README (`"The sun dipped below the horizon..."`) illustrates a mild version of this: the stylometric score was 0.6575 (in the uncertain band) even though the Groq signal correctly identified it as human at 0.20. Only the Groq signal's low score pulled the combined result into the `human` band.

### What I'd change for real deployment

Three things would need to change before this ran on a real platform: calibrated thresholds tuned against a labeled dataset of actual platform submissions; adversarial evaluation of the Groq prompt against paraphrasing and humanizing edits; and a human review queue for `uncertain` cases rather than leaving them as a dead end for creators.

---

## Spec Reflection

### One way the spec helped

Writing the confidence thresholds in `planning.md` before building the scoring function was the most consequential planning decision in the project. Specifically: deciding that the uncertain band should run from 0.40 to 0.85 and writing down *why* (false positives are worse than false negatives on a creative platform) meant that when I saw clearly AI-like text landing in `uncertain` during M4 testing, I recognized it as correct behavior rather than a bug. Without that written rationale, the natural instinct would have been to widen the AI band until the test case gave the "right" answer, which would have made the system more aggressive and more harmful to human creators.

### One way the implementation diverged

The spec called for type-token ratio (TTR) as the second stylometric metric. During M4 testing all four test inputs returned TTR > 0.87 regardless of authorship because the texts were under 100 words — the metric was returning 0.0 for all inputs. I substituted average word length, which produced meaningful discrimination at the same text lengths (4.25 chars/word for casual human text vs. 6.23 for formal AI-like text). The substitution was documented in code comments and this README rather than applied silently.

---

## AI Usage

### Instance 1: Generating the Flask skeleton and Signal 1 (Milestone 3)

I provided the Detection Signals section and API contract from `planning.md` plus the architecture diagram. I asked the AI to generate the Flask app skeleton with `POST /submit` and the `groq_signal()` function.

The generated code included a structured Groq prompt and correct JSON validation. I made two specific overrides before using it: (1) the generated code had `content_id` as a required request field — I changed it to a server-generated UUID because the milestone's curl test only sends `text` and `creator_id`; (2) the generated function didn't validate that the returned score was within [0.0, 1.0], which would let a malformed model response propagate silently — I added explicit range validation with a `ValueError`.

### Instance 2: Generating the Stylometric Signal and Confidence Scorer (Milestone 4)

I provided the Detection Signals (Signal 2 block) and Uncertainty Representation sections from `planning.md`. I asked for `stylometric_signal()` with the three planned metrics and `combine_signals()` with the 0.60/0.40 weighting.

The confidence scorer matched the thresholds correctly. The problem was the TTR calibration range: the generated code used [0.30, 0.72], but all four test inputs had TTR > 0.87 because they were short texts. The metric returned 0.0 for every input. I identified this by printing sub-metric scores separately, diagnosed it as a text-length problem, and replaced TTR with average word length before wiring Signal 2 into the endpoint.