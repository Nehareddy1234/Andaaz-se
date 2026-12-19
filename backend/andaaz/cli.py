"""Run the whole pipeline on your laptop, no deploy needed.

  # full run: uploads audio to S3, runs Transcribe, then the agent
  python -m andaaz.cli dadi.mp4 --bucket my-dev-bucket

  # skip Transcribe (reuse a transcript JSON you already have) - fastest for prompt tweaking
  python -m andaaz.cli dadi.mp4 --transcript out/transcript.json

Writes out/<name>/result.json (+ frames). Open the frontend with ?file=... to view it.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import uuid
from pathlib import Path

from . import config, media, transcribe_job
from .agent import Session, run_agent
from .transcript import find_vague, parse_transcribe_json, transcript_text


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Andaaz Se: dadi's video -> recipe")
    p.add_argument("video")
    p.add_argument("--transcript", help="Existing Transcribe JSON (skips Transcribe)")
    p.add_argument("--bucket", default=config.BUCKET, help="S3 bucket for Transcribe (or set BUCKET)")
    p.add_argument("--out", default="out")
    p.add_argument("--transcript-only", action="store_true",
                   help="Stop after printing the transcript and vague moments (no Bedrock calls)")
    a = p.parse_args(argv)

    video = Path(a.video).resolve()
    out = Path(a.out) / video.stem
    out.mkdir(parents=True, exist_ok=True)

    if a.transcript:
        data = json.loads(Path(a.transcript).read_text(encoding="utf-8"))
    else:
        if not a.bucket:
            p.error("Pass --bucket (or set BUCKET) so Transcribe can read the audio, or use --transcript.")
        import boto3
        rid = f"local-{uuid.uuid4().hex[:8]}"
        audio = media.extract_audio(video, out / "audio.flac")
        key = f"audio/{rid}.flac"
        print(f"Uploading audio to s3://{a.bucket}/{key} ...")
        boto3.client("s3", region_name=config.AWS_REGION).upload_file(str(audio), a.bucket, key)
        job = transcribe_job.start_job(rid, a.bucket, key, prefix="andaazlocal-")
        print(f"Transcribing ({job}) - usually 1-3 minutes ...")
        transcribe_job.wait_for_job(job)
        data = transcribe_job.load_transcript(a.bucket, rid)
        (out / "transcript.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Saved transcript to {out/'transcript.json'} (reuse it with --transcript)")

    segments = parse_transcribe_json(data)
    print("\n--- transcript ---\n" + transcript_text(segments))
    vague = find_vague(segments)
    print(f"\n--- {len(vague)} vague moments ---")
    for v in vague:
        print(f"  {v['start']:6.1f}s  {v['cues']}  {v['text'][:70]}")
    if a.transcript_only:
        return 0

    session = Session(video_path=video, segments=segments, work_dir=out,
                      progress=lambda m: print("  ->", m))
    print("\nRunning the agent ...")
    result = run_agent(session)

    # Make frame paths relative so the frontend can load them next to result.json
    for ev in result["evidence"]:
        if ev.get("frame"):
            ev["frame"] = str(Path(ev["frame"]).relative_to(out))
    if result.get("cover"):
        result["cover"] = str(Path(result["cover"]).relative_to(out))
    if video.parent.resolve() != out.resolve():
        shutil.copy(video, out / video.name)
    result["video"] = video.name
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nDone: {out/'result.json'}")
    print(json.dumps(result["recipe"], ensure_ascii=False, indent=2)[:2000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
