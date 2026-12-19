"""Settings read from environment variables (Lambda env or your local .env)."""
import os


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


AWS_REGION = _env("AWS_REGION", "ap-south-1")

# Model used by the Strands agent AND for looking at video frames.
# Must be a vision-capable model enabled in your Bedrock console for AWS_REGION,
# usually a cross-region inference profile id (e.g. "apac.amazon.nova-pro-v1:0"
# or an "apac.anthropic.claude-..." id). Check Bedrock > Model access.
BEDROCK_MODEL_ID = _env("BEDROCK_MODEL_ID")
# Optional: a separate (cheaper/faster) model just for frames. Falls back to BEDROCK_MODEL_ID.
VISION_MODEL_ID = _env("VISION_MODEL_ID") or BEDROCK_MODEL_ID

# Comma-separated. More than one => Transcribe identifies languages per segment (good for Hinglish).
TRANSCRIBE_LANGUAGES = [x.strip() for x in _env("TRANSCRIBE_LANGUAGES", "hi-IN,en-IN").split(",") if x.strip()]

BUCKET = _env("BUCKET")            # set by SAM in Lambda; needed locally only to run Transcribe
TABLE = _env("TABLE")              # DynamoDB table name (Lambda only)

# How many frame lookups the agent may make per video (cost/time guard).
MAX_LOOKS = int(_env("MAX_LOOKS", "12"))


def require_model() -> str:
    if not BEDROCK_MODEL_ID:
        raise RuntimeError(
            "BEDROCK_MODEL_ID is not set. Pick a vision-capable model enabled in "
            f"Bedrock for {AWS_REGION} and export BEDROCK_MODEL_ID=<inference profile id>."
        )
    return BEDROCK_MODEL_ID
