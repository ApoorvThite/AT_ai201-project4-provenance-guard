import os
import uuid
from datetime import datetime, timezone

from flask import Flask, request, jsonify
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from dotenv import load_dotenv

load_dotenv()

from signals.groq_signal import groq_signal
from signals.stylometric_signal import stylometric_signal
from signals.confidence import combine_signals, classify
from signals.labels import generate_label
from db import init_db, log_submission, log_appeal, get_log, get_submission_by_content_id

app = Flask(__name__)
init_db()

# ---------------------------------------------------------------------------
# Rate limiting (planning.md: 5/min, 30/hour per IP)
# Rationale: a writer submitting their own work wouldn't exceed 5 pieces/min.
# 30/hour covers a full active session. Above that the traffic looks automated.
# ---------------------------------------------------------------------------
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/submit", methods=["POST"])
@limiter.limit("5 per minute;30 per hour")
def submit():
    data = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "Request body must be valid JSON"}), 400

    missing = [f for f in ("creator_id", "text") if not data.get(f)]
    if missing:
        return jsonify({"error": f"Missing required fields: {', '.join(missing)}"}), 400

    creator_id = str(data["creator_id"])
    text       = str(data["text"])
    content_id = str(uuid.uuid4())

    # --- Signal 1: Groq LLM ---
    try:
        groq_result    = groq_signal(text)
        groq_score     = groq_result["score"]
        groq_rationale = groq_result["rationale"]
    except Exception as e:
        return jsonify({"error": f"Signal 1 (Groq) failed: {str(e)}"}), 502

    # --- Signal 2: Stylometrics ---
    stylo_result      = stylometric_signal(text)
    stylometric_score = stylo_result["score"]
    stylo_metrics     = stylo_result["metrics"]

    # --- Confidence scoring (0.60 * S1 + 0.40 * S2) ---
    confidence  = combine_signals(groq_score, stylometric_score)
    attribution = classify(confidence)

    # --- Transparency label (verbatim from planning.md) ---
    label_result  = generate_label(confidence, attribution)
    label_text    = label_result["label_text"]
    label_variant = label_result["label_variant"]

    # --- Audit log ---
    timestamp = datetime.now(timezone.utc).isoformat()
    log_entry = {
        "entry_id":          str(uuid.uuid4()),
        "content_id":        content_id,
        "creator_id":        creator_id,
        "timestamp":         timestamp,
        "attribution":       attribution,
        "confidence":        confidence,
        "llm_score":         groq_score,
        "stylometric_score": stylometric_score,
        "label_variant":     label_variant,
        "status":            "classified",
    }
    log_submission(log_entry)

    return jsonify({
        "content_id":  content_id,
        "creator_id":  creator_id,
        "attribution": attribution,
        "confidence":  confidence,
        "label_text":  label_text,
        "label_variant": label_variant,
        "signal_scores": {
            "groq":               groq_score,
            "groq_rationale":     groq_rationale,
            "stylometric":        stylometric_score,
            "stylometric_detail": stylo_metrics,
        },
        "status": "classified",
    }), 200


@app.route("/appeal", methods=["POST"])
def appeal():
    data = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "Request body must be valid JSON"}), 400

    # The milestone uses "creator_reasoning"; accept both for flexibility
    reason = data.get("creator_reasoning") or data.get("reason", "")
    missing = []
    if not data.get("content_id"):
        missing.append("content_id")
    if not reason:
        missing.append("creator_reasoning")
    if missing:
        return jsonify({"error": f"Missing required fields: {', '.join(missing)}"}), 400

    content_id = str(data["content_id"])
    reason     = str(reason)[:1000]   # cap at 1000 chars per spec

    # creator_id is optional per milestone curl example — default to "anonymous"
    creator_id = str(data.get("creator_id", "anonymous"))

    if len(reason) == 0:
        return jsonify({"error": "creator_reasoning cannot be empty"}), 400

    # Verify the original submission exists
    original = get_submission_by_content_id(content_id)
    if not original:
        return jsonify({
            "error": f"No submission found for content_id '{content_id}'"
        }), 404

    appeal_id = str(uuid.uuid4())
    timestamp = datetime.now(timezone.utc).isoformat()

    log_entry = {
        "entry_id":          str(uuid.uuid4()),
        "content_id":        content_id,
        "creator_id":        creator_id,
        "timestamp":         timestamp,
        "appeal_reason":     reason,
        "status":            "under_review",
    }
    log_appeal(log_entry)

    return jsonify({
        "appeal_id":  appeal_id,
        "content_id": content_id,
        "status":     "under_review",
        "message":    "Your appeal has been received and is under review.",
    }), 200


@app.route("/log", methods=["GET"])
def audit_log():
    content_id = request.args.get("content_id")
    entries    = get_log(content_id=content_id, limit=50)
    clean      = [{k: v for k, v in e.items() if k != "raw"} for e in entries]
    return jsonify({"entries": clean}), 200


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200


@app.errorhandler(429)
def rate_limit_exceeded(e):
    return jsonify({
        "error": "Rate limit exceeded",
        "message": "Too many submissions. Please wait before submitting again.",
        "retry_after": str(e.description),
    }), 429


if __name__ == "__main__":
    app.run(debug=True, port=5001)