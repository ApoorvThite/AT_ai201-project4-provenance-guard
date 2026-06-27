# Provenance Guard — Planning Document

## Architecture

### System Narrative

A piece of text enters the system via `POST /submit`. The endpoint passes the raw text through two independent detection signals: a Groq LLM call (Signal 1) and a stylometric heuristic analyzer (Signal 2). Each signal returns a score between 0 and 1 representing the probability that the content is AI-generated. These two scores are combined using a weighted average into a single confidence score. The confidence score is then mapped to one of three transparency label variants. The final response — attribution result, confidence score, transparency label text, and individual signal scores — is returned to the caller. Every step, including which signals fired, what they returned, and what label was assigned, is written to the audit log before the response is sent.

An appeal enters via `POST /appeal`. The system looks up the original submission by `content_id`, logs the creator's reasoning alongside the original decision, and flips the content's status to `"under_review"`. No automated re-classification occurs. The appeal and its associated original decision are both visible in the audit log.

### Diagram

```
SUBMISSION FLOW
===============

POST /submit
  { content_id, text, creator_id }
        |
        v
+-------------------+
|  Signal 1: Groq   |  — LLM prompt asking model to assess AI likelihood
|  llama-3.3-70b    |  — Returns: { score: 0.0–1.0, rationale: string }
+-------------------+
        |
        v
+----------------------------+
|  Signal 2: Stylometrics    |  — Pure Python heuristics on text properties
|  (avg sentence length,     |  — Returns: { score: 0.0–1.0, metrics: dict }
|   type-token ratio,        |
|   punctuation variance,    |
|   paragraph length std)    |
+----------------------------+
        |
        v
+---------------------------+
|  Confidence Scorer        |  — Weighted average: 0.60 * S1 + 0.40 * S2
|  Combined score: 0.0–1.0  |  — Returns: { confidence: float }
+---------------------------+
        |
        v
+---------------------------+
|  Label Generator          |  — Maps confidence → label variant
|  3 variants               |  — Returns: { label_text: string, result: string }
+---------------------------+
        |
        v
+---------------------------+
|  Audit Logger             |  — Writes structured entry to SQLite
|  (SQLite)                 |  — Fields: content_id, creator_id, signal_scores,
|                           |     confidence, label_variant, timestamp, status
+---------------------------+
        |
        v
Response:
{
  content_id, creator_id,
  attribution: "ai" | "human" | "uncertain",
  confidence: float,
  label_text: string,
  signal_scores: { groq: float, stylometric: float },
  status: "reviewed"
}


APPEAL FLOW
===========

POST /appeal
  { content_id, creator_id, reason }
        |
        v
+---------------------------+
|  Lookup original decision |  — Fetches audit log entry by content_id
|  from audit log           |
+---------------------------+
        |
        v
+---------------------------+
|  Audit Logger             |  — Appends appeal entry:
|  (SQLite)                 |     { appeal_id, content_id, creator_id,
|                           |       reason, original_confidence,
|                           |       original_label, timestamp }
+---------------------------+
        |
        v
+---------------------------+
|  Status Updater           |  — Sets content status → "under_review"
+---------------------------+
        |
        v
Response:
{
  appeal_id,
  content_id,
  status: "under_review",
  message: "Your appeal has been received and is under review."
}
```

---

## Detection Signals

### Signal 1: Groq LLM (llama-3.3-70b-versatile)

**What it measures:** Holistic linguistic quality — naturalness of phrasing, sentence variety, idiomatic expression, tonal consistency, and the presence of stylistic quirks that are characteristic of human writing (deliberate imperfection, unexpected word choice, subjective asides).

**Why it differs between human and AI writing:** AI-generated text tends toward balanced sentence structures, consistent formality, avoidance of awkward phrasing, and a kind of frictionless clarity. Human writing introduces unpredictable variation — tangents, tonal shifts, colloquialisms, and structural choices that don't always optimize for readability. A language model asked to assess this can often detect the pattern of another model's output.

**Signal output:** A float between 0.0 and 1.0 representing estimated probability of AI authorship, plus a short rationale string. Delivered via a structured prompt instructing the model to respond in JSON.

**Blind spots:** The model may be biased toward flagging text that resembles a *different* AI model's output, not AI text in general. Highly polished human writing (professional editors, technical writers) may score high. The model can be fooled by deliberate paraphrasing or humanizing edits applied to AI-generated text.

---

### Signal 2: Stylometric Heuristics (Pure Python)

**What it measures:** Surface-level statistical properties of the text: average sentence length, type-token ratio (vocabulary richness), punctuation pattern variance, and standard deviation of paragraph lengths.

**Why it differs between human and AI writing:** AI-generated text tends to exhibit low variance across these metrics — sentences are similar in length, vocabulary is consistent, paragraphs are balanced. Human writing is messier: one short punchy sentence followed by a long complex one, a sudden proper noun, a paragraph that runs long. High uniformity across stylometric features is a weak but real signal of AI generation.

**Signal output:** A float between 0.0 and 1.0. Calculated as a weighted combination of individual sub-metric scores, each normalized to [0, 1]. A score near 1.0 means the text exhibits the uniformity typical of AI output.

**Blind spots:** Simple or minimalist human writing styles (short story authors, minimalist poets, non-native English writers, children's content) will score high on this signal due to naturally low variance. Academic writing may also score high due to its structural regularity. This signal cannot detect semantic AI patterns — only surface-level uniformity.

---

### Signal Combination

Combined confidence = **0.60 × Signal 1 (Groq)** + **0.40 × Signal 2 (Stylometrics)**

Groq carries more weight because it captures semantic and stylistic patterns that stylometrics cannot. Stylometrics is a useful corroborating signal but is easier to fool and more prone to false positives on minimalist human writing.

---

## Uncertainty Representation

### Confidence Score Design

The confidence score is a float between 0.0 and 1.0 representing estimated probability of AI authorship.

- **0.0** = system is highly confident the content is human-written
- **0.5** = genuine uncertainty; the system cannot distinguish
- **1.0** = system is highly confident the content is AI-generated

A score of **0.5** should feel meaningfully different from a score of **0.95**. At 0.5, the label should communicate honest uncertainty. At 0.95, the label can make a stronger claim — but even then, the label must acknowledge the system can be wrong and that an appeal is available.

### Thresholds

| Confidence Range | Classification | Reasoning |
|---|---|---|
| 0.00 – 0.39 | `human` | Strong evidence of human authorship across both signals |
| 0.40 – 0.85 | `uncertain` | Mixed or weak signals; intentionally wide band to minimize false positives |
| 0.86 – 1.00 | `ai` | Strong agreement across both signals that content is AI-generated |

**The uncertain band is intentionally wide.** A false positive — labeling human work as AI-generated — causes direct harm to a creator's reputation. A false negative — missing AI-generated content — is a product quality issue, but not one that harms an individual. The thresholds reflect this asymmetry: the system requires strong evidence before making a high-confidence AI claim.

---

## Transparency Label

Three label variants. These are the verbatim strings the system will display to end users.

### Variant 1: High-Confidence AI (`confidence > 0.85`)

```
⚠️ AI-Generated Content Likely

Our analysis suggests this work was probably generated by an AI writing tool
(confidence: {confidence_pct}%). This assessment is based on automated signals
and may not be accurate.

If you're the creator and believe this is wrong, you can submit an appeal below.
```

### Variant 2: Uncertain (`confidence 0.40 – 0.85`)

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

*Note: `{confidence_pct}` is filled in at render time as `round((1 - confidence) * 100)` for the human label and `round(confidence * 100)` for the AI label.*

---

## Appeals Workflow

### Who can appeal

Any creator who submitted content can appeal its classification using their `creator_id` and `content_id`.

### What they provide

- `content_id` — identifies the original submission
- `creator_id` — must match the original submitter
- `reason` — free-text field (required, max 1000 characters) explaining why they believe the classification is incorrect

### What the system does

1. Validates that `content_id` exists and `creator_id` matches the original submission
2. Creates a new audit log entry of type `"appeal"` containing: `appeal_id`, `content_id`, `creator_id`, `reason`, `original_confidence`, `original_label`, `timestamp`
3. Updates the content's status field from `"reviewed"` to `"under_review"`
4. Returns a confirmation response with `appeal_id` and `status: "under_review"`

No automated re-classification is triggered. The appeal goes to a human review queue.

### What a human reviewer sees (via GET /log)

The audit log entry for the original submission plus the linked appeal entry, including: the original text's `content_id`, the confidence score that triggered the label, the specific signals that fired, the creator's appeal reason, and a timestamp for each event.

---

## Edge Cases

### Edge Case 1: Minimalist or repetitive poetry

A short poem with simple vocabulary, consistent line lengths, and deliberate repetition (e.g., anaphora) will trigger high stylometric AI scores because its surface statistics resemble AI uniformity. The Groq signal may or may not catch the poetic intent. This is the primary false positive risk. Mitigation: the wide uncertain band (0.40–0.85) is designed to catch these cases before they become high-confidence AI labels.

### Edge Case 2: AI-generated content that has been lightly edited by a human

A creator generates text with an AI tool and then edits it — changing specific words, restructuring sentences, adding personal details. The stylometric signal will likely drop because variance increases. The Groq signal may also be fooled. The system will likely return an uncertain label, which is the correct behavior: the content *is* ambiguous because it involved both AI and human input.

### Edge Case 3: Very short submissions (under 50 words)

Stylometric heuristics become unreliable at very short lengths — there aren't enough sentences to measure variance. The signal should be down-weighted or flagged as low-confidence for short inputs. The Groq signal still works on short text. For submissions under 50 words, the system should note in the response that confidence may be reduced due to content length.

### Edge Case 4: Non-native English writing

A human writer with limited English proficiency may write with simplified vocabulary, short consistent sentences, and limited punctuation — all of which score as AI-like on stylometric signals. Groq may flag it as well because it lacks idiomatic complexity. This is a known limitation and the primary reason the uncertain band is wide.

---

## API Surface

### POST /submit

**Request:**
```json
{
  "content_id": "string (required)",
  "creator_id": "string (required)",
  "text": "string (required)"
}
```

**Response:**
```json
{
  "content_id": "string",
  "creator_id": "string",
  "attribution": "ai | human | uncertain",
  "confidence": 0.0,
  "label_text": "string",
  "signal_scores": {
    "groq": 0.0,
    "stylometric": 0.0
  },
  "status": "reviewed"
}
```

---

### POST /appeal

**Request:**
```json
{
  "content_id": "string (required)",
  "creator_id": "string (required)",
  "reason": "string (required, max 1000 chars)"
}
```

**Response:**
```json
{
  "appeal_id": "string",
  "content_id": "string",
  "status": "under_review",
  "message": "Your appeal has been received and is under review."
}
```

---

### GET /log

**Query params (optional):** `?content_id=<id>`

**Response:**
```json
{
  "entries": [
    {
      "entry_id": "string",
      "type": "submission | appeal",
      "content_id": "string",
      "creator_id": "string",
      "confidence": 0.0,
      "attribution": "ai | human | uncertain",
      "signal_scores": { "groq": 0.0, "stylometric": 0.0 },
      "label_variant": "high_confidence_ai | uncertain | high_confidence_human",
      "status": "reviewed | under_review",
      "timestamp": "ISO 8601",
      "appeal_reason": "string (only for type: appeal)"
    }
  ]
}
```

---

## AI Tool Plan

### Milestone 3 — Flask skeleton + Signal 1 (Groq)

**Spec sections to provide:** Detection Signals (Signal 1 block only), API Surface (POST /submit schema), Architecture diagram (submission flow only)

**What to ask for:**
1. Flask app skeleton with `POST /submit` endpoint that accepts and validates the request schema
2. `groq_signal(text)` function that sends a structured prompt to `llama-3.3-70b-versatile` and returns `{ "score": float, "rationale": string }`
3. Prompt template to include in the request

**How to verify:**
- Call `groq_signal()` directly with 3 test inputs: an obvious AI text (generic blog intro), an obvious human text (personal anecdote with idiomatic quirks), and an ambiguous text
- Check that scores are meaningfully different across the three (not all clustered near 0.5)
- Check that the endpoint returns the correct schema fields before wiring in Signal 2

---

### Milestone 4 — Signal 2 + Confidence Scoring

**Spec sections to provide:** Detection Signals (Signal 2 block), Uncertainty Representation (thresholds + weighting), Architecture diagram (submission flow)

**What to ask for:**
1. `stylometric_signal(text)` function returning `{ "score": float, "metrics": dict }` using only Python stdlib
2. `combine_signals(groq_score, stylometric_score)` function applying the 0.60/0.40 weighted average
3. `classify(confidence)` function mapping a confidence float to `"ai" | "human" | "uncertain"` using the defined thresholds

**How to verify:**
- Test with the same 3 inputs used in M3, now with both signals
- Check: do scores vary meaningfully? Does obviously AI text score > 0.85? Does clearly human text score < 0.40?
- Deliberately test the edge case: submit a short, repetitive poem and confirm it lands in the uncertain band (0.40–0.85), not high-confidence AI

---

### Milestone 5 — Transparency Labels + Appeals + Audit Log + Rate Limiting

**Spec sections to provide:** Transparency Label (all 3 variants verbatim), Appeals Workflow, API Surface (POST /appeal and GET /log schemas), Architecture diagram (both flows)

**What to ask for:**
1. `generate_label(confidence, attribution)` function that returns the correct verbatim label text with confidence percentage filled in
2. SQLite schema and `log_decision()` / `log_appeal()` functions
3. `POST /appeal` endpoint implementation
4. `GET /log` endpoint with optional `content_id` filter
5. Flask-Limiter setup on `POST /submit` with the configured rate limits

**How to verify:**
- Hit all three label variants by submitting text that lands in each band; confirm the verbatim text matches the spec
- Submit an appeal, check the status flips to `under_review`, check `GET /log` shows both the original decision and the linked appeal entry
- Verify rate limiting triggers after the configured limit

---

## Rate Limiting

**Limits chosen:**

| Window | Limit | Reasoning |
|---|---|---|
| Per IP, per minute | 5 requests | A legitimate creator submitting work wouldn't submit more than a few pieces per minute. 5 gives reasonable headroom for retries without enabling bulk automated submission. |
| Per IP, per hour | 30 requests | A realistic upper bound for a single creator working on a platform in a session. Beyond 30 submissions per hour, the traffic pattern looks automated. |

**Reasoning for these specific values:** A writing platform's primary use case is creators submitting individual pieces of work — a poem, a blog post, a short story. The submission cadence should be measured in minutes per piece, not seconds. An adversary trying to flood the system to extract detection patterns would need to stay under 5/minute, which still allows them to submit 300 pieces per hour if they spread across IPs — rate limiting here is about friction and logging, not total prevention.