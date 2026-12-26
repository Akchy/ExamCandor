class ExamReviewError(Exception):
    """Base class for all errors raised by this package."""


class VideoExtractionError(ExamReviewError):
    """Raised when a video file cannot be opened or read."""


class VisionAnalysisError(ExamReviewError):
    """Raised when a frame cannot be analyzed after retries."""


class OllamaUnavailableError(ExamReviewError):
    """Raised when the Ollama server/model cannot be reached after retries."""


class RuleEvaluationError(ExamReviewError):
    """Raised when rule evaluation fails after retries."""


class ProcessingCancelled(ExamReviewError):
    """Raised inside a running chunk when the user pauses/stops processing."""


def is_repetition_abort(exc: Exception) -> bool:
    """True when Ollama stopped an answer because the model kept repeating itself.

    Ollama 0.40+ returns this as an HTTP 500 ("prediction aborted, token repeat limit
    reached"). It is a bad answer for one input, not a sign that Ollama is down.
    """
    return "repeat limit" in str(exc).lower()
