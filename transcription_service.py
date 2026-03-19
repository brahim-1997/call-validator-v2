"""
Transcription Service (Whisper)
================================
Converts audio recordings to text using OpenAI Whisper (runs locally, free).

Install Whisper once with:
    pip install openai-whisper

If Whisper is not installed the module falls back to a DEMO transcript so the
rest of the application still works for development and testing.
"""

import os
import time

# ── Optional Whisper import ───────────────────────────────────────────────────
try:
    import whisper
    WHISPER_AVAILABLE = True
    print("[Whisper] Library loaded OK.")
except ImportError:
    WHISPER_AVAILABLE = False
    print("[Whisper] Not installed — running in DEMO mode.")

# Cache the loaded model so we don't reload it on every request.
_model = None


def _get_model(model_size: str = "base"):
    """Load and cache the Whisper model."""
    global _model
    if _model is None:
        print(f"[Whisper] Loading model '{model_size}' (first run may take a minute)…")
        _model = whisper.load_model(model_size)
        print("[Whisper] Model loaded.")
    return _model


def transcribe(audio_path: str, language: str = "fr") -> dict:
    """
    Transcribe an audio file and return a structured result.

    Returns:
        {
            "success":   True,
            "text":      "full transcript as a single string",
            "segments":  [{"start": 0.0, "end": 3.5, "text": "Bonjour..."}, ...],
            "language":  "fr",
            "duration":  125.4,   # seconds
        }

    On failure:
        {"success": False, "error": "message"}
    """
    if not os.path.isfile(audio_path):
        return {"success": False, "error": f"File not found: {audio_path}"}

    # ── DEMO mode (Whisper not installed) ─────────────────────────────────────
    if not WHISPER_AVAILABLE:
        return _demo_transcript(audio_path)

    # ── Real Whisper transcription ─────────────────────────────────────────────
    try:
        model = _get_model("base")  # Use "small" or "medium" for better accuracy
        print(f"[Whisper] Transcribing '{audio_path}'…")
        result = model.transcribe(audio_path, language=language, verbose=False)

        segments = [
            {"start": seg["start"], "end": seg["end"], "text": seg["text"].strip()}
            for seg in result.get("segments", [])
        ]

        # Estimate duration from last segment
        duration = segments[-1]["end"] if segments else 0.0

        return {
            "success":  True,
            "text":     result["text"].strip(),
            "segments": segments,
            "language": result.get("language", language),
            "duration": duration,
        }

    except Exception as exc:
        return {"success": False, "error": str(exc)}


def _demo_transcript(audio_path: str) -> dict:
    """
    Return a realistic fake transcript for demo/testing purposes.
    Includes all the required expressions so the demo shows an OK result.
    """
    time.sleep(1)  # Simulate processing time

    fake_text = (
        "Bonjour, je suis votre conseiller et je vous appelle concernant votre contrat. "
        "Je vous informe que cet appel enregistré sera conservé à des fins de qualité. "
        "Nous vous proposons l'assurance les mandarins oriass 123456 qui couvre l'ensemble "
        "de vos besoins. Vous disposez d'un droit de rétractation de 14 jours. "
        "Les conditions générales vous seront envoyées par courrier. "
        "Avez-vous des questions concernant notre offre ?"
    )

    segments = [
        {"start": 0.0,   "end": 4.2,   "text": "Bonjour, je suis votre conseiller et je vous appelle concernant votre contrat."},
        {"start": 4.2,   "end": 9.5,   "text": "Je vous informe que cet appel enregistré sera conservé à des fins de qualité."},
        {"start": 9.5,   "end": 18.0,  "text": "Nous vous proposons l'assurance les mandarins oriass 123456 qui couvre l'ensemble de vos besoins."},
        {"start": 18.0,  "end": 24.3,  "text": "Vous disposez d'un droit de rétractation de 14 jours."},
        {"start": 24.3,  "end": 32.1,  "text": "Les conditions générales vous seront envoyées par courrier."},
        {"start": 32.1,  "end": 40.0,  "text": "Avez-vous des questions concernant notre offre ?"},
    ]

    return {
        "success":  True,
        "text":     fake_text,
        "segments": segments,
        "language": "fr",
        "duration": 40.0,
        "demo":     True,
    }


def find_expression_in_segments(expression: str, segments: list[dict]) -> dict:
    """
    Search for an expression across all transcript segments.

    Returns:
        {
            "found":     True,
            "timestamp": 9.5,          # start of the segment where found
            "context":   "...text..."  # the segment text
        }
    or
        {"found": False, "timestamp": None, "context": None}
    """
    expression_lower = expression.lower().strip()

    for seg in segments:
        if expression_lower in seg["text"].lower():
            return {
                "found":     True,
                "timestamp": seg["start"],
                "context":   seg["text"].strip(),
            }

    return {"found": False, "timestamp": None, "context": None}
