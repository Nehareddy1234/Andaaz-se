"""Start Amazon Transcribe jobs and fetch their results."""
from __future__ import annotations

import json
import time

import boto3

from . import config

JOB_PREFIX = "andaaz-"


def _client():
    return boto3.client("transcribe", region_name=config.AWS_REGION)


def start_job(recipe_id: str, bucket: str, audio_key: str, prefix: str = JOB_PREFIX) -> str:
    # Local runs use a different prefix so the deployed Lambda ignores them.
    name = f"{prefix}{recipe_id}"
    params = dict(
        TranscriptionJobName=name,
        Media={"MediaFileUri": f"s3://{bucket}/{audio_key}"},
        MediaFormat="flac",
        OutputBucketName=bucket,
        OutputKey=f"transcripts/{recipe_id}.json",
    )
    langs = config.TRANSCRIBE_LANGUAGES
    if len(langs) > 1:
        params.update(IdentifyMultipleLanguages=True, LanguageOptions=langs)
    else:
        params["LanguageCode"] = langs[0]
    _client().start_transcription_job(**params)
    return name


def recipe_id_from_job(job_name: str) -> str:
    return job_name[len(JOB_PREFIX):] if job_name.startswith(JOB_PREFIX) else job_name


def load_transcript(bucket: str, recipe_id: str) -> dict:
    s3 = boto3.client("s3", region_name=config.AWS_REGION)
    body = s3.get_object(Bucket=bucket, Key=f"transcripts/{recipe_id}.json")["Body"].read()
    return json.loads(body)


def wait_for_job(job_name: str, poll: float = 5.0, timeout: float = 1200) -> str:
    """Local use only. Lambda uses the EventBridge completion event instead."""
    client = _client()
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get_transcription_job(TranscriptionJobName=job_name)["TranscriptionJob"]
        status = job["TranscriptionJobStatus"]
        if status in ("COMPLETED", "FAILED"):
            if status == "FAILED":
                raise RuntimeError(f"Transcribe failed: {job.get('FailureReason')}")
            return status
        time.sleep(poll)
    raise TimeoutError("Transcribe job took too long")
