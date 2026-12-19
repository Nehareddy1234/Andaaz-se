"""Ask a Bedrock vision model about a few video frames (Converse API)."""
from __future__ import annotations

from pathlib import Path

import boto3

from . import config

_client = None


def _bedrock():
    global _client
    if _client is None:
        _client = boto3.client("bedrock-runtime", region_name=config.AWS_REGION)
    return _client


VISION_SYSTEM = (
    "You are looking at frames from a home cooking video of an Indian grandmother. "
    "Answer only what the frames show. When asked for a quantity, estimate it in standard "
    "kitchen units by comparing with objects in view (katori ~150 ml, steel tablespoon ~15 ml, "
    "palm/hand size, pan size). Describe colour, texture and consistency precisely. "
    "Say clearly if the frames don't show enough. Keep it under 80 words."
)


def ask_about_frames(frames: list[Path], question: str, context: str = "") -> str:
    if not frames:
        return "No frames could be extracted at that time."
    content = []
    for f in frames:
        content.append({"image": {"format": "jpeg", "source": {"bytes": Path(f).read_bytes()}}})
    prompt = question if not context else f"What she is saying around this moment: {context}\n\n{question}"
    content.append({"text": prompt})
    resp = _bedrock().converse(
        modelId=config.VISION_MODEL_ID or config.require_model(),
        system=[{"text": VISION_SYSTEM}],
        messages=[{"role": "user", "content": content}],
        inferenceConfig={"maxTokens": 300, "temperature": 0.2},
    )
    parts = resp["output"]["message"]["content"]
    return " ".join(p.get("text", "") for p in parts).strip()
