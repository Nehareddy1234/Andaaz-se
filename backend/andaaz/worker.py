"""Lambda handlers for the processing pipeline (runs in the container image).

start_handler   : S3 upload (uploads/<id>/...) -> extract audio -> start Transcribe
process_handler : EventBridge "Transcribe Job State Change" -> run the Strands agent -> save
"""
from __future__ import annotations

import json
import logging
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote_plus

import boto3

from . import config, media, transcribe_job
from .agent import Session, run_agent
from .transcript import parse_transcribe_json

log = logging.getLogger()
log.setLevel(logging.INFO)

s3 = boto3.client("s3", region_name=config.AWS_REGION)
table = boto3.resource("dynamodb", region_name=config.AWS_REGION).Table(config.TABLE) if config.TABLE else None


def set_status(recipe_id: str, status: str, **extra) -> None:
    names = {"#s": "status"}
    values = {":s": status, ":u": int(time.time())}
    expr = "SET #s = :s, updated_at = :u"
    for i, (k, v) in enumerate(extra.items()):
        names[f"#k{i}"] = k
        values[f":v{i}"] = v
        expr += f", #k{i} = :v{i}"
    table.update_item(Key={"id": recipe_id}, UpdateExpression=expr,
                      ExpressionAttributeNames=names, ExpressionAttributeValues=values)


def log_event(recipe_id: str, msg: str) -> None:
    """Append a line to the live activity feed the progress screen shows."""
    entry = {"t": int(time.time()), "msg": msg[:200]}
    table.update_item(
        Key={"id": recipe_id},
        UpdateExpression="SET #l = list_append(if_not_exists(#l, :empty), :e), progress = :m",
        ExpressionAttributeNames={"#l": "log"},
        ExpressionAttributeValues={":e": [entry], ":empty": [], ":m": msg[:200]})


def start_handler(event, _context):
    for rec in event.get("Records", []):
        bucket = rec["s3"]["bucket"]["name"]
        key = unquote_plus(rec["s3"]["object"]["key"])          # uploads/<id>/video.<ext>
        recipe_id = key.split("/")[1]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                video = Path(tmp) / Path(key).name
                s3.download_file(bucket, key, str(video))
                audio = media.extract_audio(video, Path(tmp) / "audio.flac")
                audio_key = f"audio/{recipe_id}.flac"
                s3.upload_file(str(audio), bucket, audio_key)
            job = transcribe_job.start_job(recipe_id, bucket, audio_key)
            set_status(recipe_id, "transcribing", video_key=key, job=job)
            log_event(recipe_id, "Video received. Listening to dadi (Amazon Transcribe, Hindi + English)...")
        except Exception as e:  # noqa: BLE001
            log.exception("start failed")
            set_status(recipe_id, "failed", error=f"Couldn't start transcription: {e}")


def process_handler(event, _context):
    detail = event.get("detail", {})
    recipe_id = transcribe_job.recipe_id_from_job(detail.get("TranscriptionJobName", ""))
    if detail.get("TranscriptionJobStatus") != "COMPLETED":
        set_status(recipe_id, "failed", error=detail.get("FailureReason", "Transcription failed"))
        return
    bucket = config.BUCKET
    item = table.get_item(Key={"id": recipe_id}).get("Item")
    if not item or not item.get("video_key"):
        log.warning("No recipe record for job %s, ignoring", recipe_id)
        return
    video_key = item["video_key"]
    try:
        set_status(recipe_id, "cooking")
        segments = parse_transcribe_json(transcribe_job.load_transcript(bucket, recipe_id))
        log_event(recipe_id, f"Heard {len(segments)} lines. The agent is reading them...")
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / Path(video_key).name
            s3.download_file(bucket, video_key, str(video))

            def store_frame(path: Path, seconds: float) -> str:
                key = f"frames/{recipe_id}/{seconds:08.2f}.jpg"
                s3.upload_file(str(path), bucket, key, ExtraArgs={"ContentType": "image/jpeg"})
                return key

            def progress(msg: str) -> None:
                try:
                    log_event(recipe_id, msg)
                except Exception:  # noqa: BLE001
                    pass

            session = Session(video_path=video, segments=segments, work_dir=Path(tmp),
                              store_frame=store_frame, progress=progress)
            result = run_agent(session)
        # Stored as a JSON string: avoids DynamoDB's float/Decimal headaches.
        set_status(recipe_id, "ready", result_json=json.dumps(result, ensure_ascii=False),
                   recipe_title=result["recipe"].get("title", ""), cover_key=result.get("cover") or "")
        log_event(recipe_id, "Recipe ready!")
    except Exception as e:  # noqa: BLE001
        log.exception("process failed")
        set_status(recipe_id, "failed", error=str(e)[:500])
