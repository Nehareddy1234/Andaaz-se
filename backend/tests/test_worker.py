"""Worker Lambdas end to end on moto, with Transcribe + the agent stubbed."""
import importlib
import json

import boto3
import pytest
from botocore.stub import Stubber

moto = pytest.importorskip("moto")
from tests.test_pipeline import video  # noqa: F401  (reuse the generated test video)

SAMPLE_TRANSCRIPT = {"results": {"items": [
    {"type": "pronunciation", "start_time": "1.0", "end_time": "1.4", "alternatives": [{"content": "थोड़ा"}]},
    {"type": "pronunciation", "start_time": "1.5", "end_time": "1.9", "alternatives": [{"content": "घी"}]}]}}


def test_transcribe_params_are_valid():
    """Stubber checks our request against the real Transcribe API model (multi-language mode)."""
    from andaaz import transcribe_job
    client = boto3.client("transcribe", region_name="ap-south-1")
    stub = Stubber(client)
    stub.add_response("start_transcription_job", {}, {
        "TranscriptionJobName": "andaaz-abc", "Media": {"MediaFileUri": "s3://bk/audio/abc.flac"},
        "MediaFormat": "flac", "OutputBucketName": "bk", "OutputKey": "transcripts/abc.json",
        "IdentifyMultipleLanguages": True, "LanguageOptions": ["hi-IN", "en-IN"]})
    with stub:
        transcribe_job._client = lambda: client
        assert transcribe_job.start_job("abc", "bk", "audio/abc.flac") == "andaaz-abc"
    stub.assert_no_pending_responses()


def test_worker_flow(video, monkeypatch):  # noqa: F811
    with moto.mock_aws():
        monkeypatch.setenv("AWS_REGION", "ap-south-1")
        monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
        monkeypatch.setenv("BUCKET", "test-bucket")
        monkeypatch.setenv("TABLE", "t")
        monkeypatch.setenv("BEDROCK_MODEL_ID", "dummy")
        s3 = boto3.client("s3")
        s3.create_bucket(Bucket="test-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        ddb = boto3.resource("dynamodb")
        ddb.create_table(TableName="t", BillingMode="PAY_PER_REQUEST",
                         AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
                         KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}])
        from andaaz import config, worker
        importlib.reload(config); importlib.reload(worker)

        key = "uploads/r1/video.mov"
        s3.upload_file(str(video), "test-bucket", key)
        ddb.Table("t").put_item(Item={"id": "r1", "status": "uploading", "video_key": key})
        started = []
        monkeypatch.setattr(worker.transcribe_job, "start_job",
                            lambda rid, b, ak: started.append((rid, ak)) or f"andaaz-{rid}")
        worker.start_handler({"Records": [{"s3": {"bucket": {"name": "test-bucket"}, "object": {"key": key}}}]}, None)
        assert started == [("r1", "audio/r1.flac")]
        s3.head_object(Bucket="test-bucket", Key="audio/r1.flac")
        assert ddb.Table("t").get_item(Key={"id": "r1"})["Item"]["status"] == "transcribing"

        s3.put_object(Bucket="test-bucket", Key="transcripts/r1.json", Body=json.dumps(SAMPLE_TRANSCRIPT))

        def fake_agent(session):
            assert session.video_path.exists() and session.segments[0].text == "थोड़ा घी"
            session.store_frame(session.video_path, 1.0)
            session.progress("Looking at 00:01: How much ghee?")
            return {"recipe": {"title": "t"}, "evidence": [], "transcript": [], "duration": 12.5}
        monkeypatch.setattr(worker, "run_agent", fake_agent)
        worker.process_handler({"detail": {"TranscriptionJobName": "andaaz-r1",
                                           "TranscriptionJobStatus": "COMPLETED"}}, None)
        item = ddb.Table("t").get_item(Key={"id": "r1"})["Item"]
        assert item["status"] == "ready", item.get("error")
        assert json.loads(item["result_json"])["duration"] == 12.5
        assert item["recipe_title"] == "t"
        msgs = [e["msg"] for e in item["log"]]
        assert msgs[0].startswith("Video received") and "How much ghee?" in msgs[-2] and msgs[-1] == "Recipe ready!"
        s3.head_object(Bucket="test-bucket", Key="frames/r1/00001.00.jpg")

        # unknown job (e.g. someone else's) is ignored, failed job is recorded
        worker.process_handler({"detail": {"TranscriptionJobName": "andaaz-zzz", "TranscriptionJobStatus": "COMPLETED"}}, None)
        worker.process_handler({"detail": {"TranscriptionJobName": "andaaz-r1", "TranscriptionJobStatus": "FAILED",
                                           "FailureReason": "bad audio"}}, None)
        assert ddb.Table("t").get_item(Key={"id": "r1"})["Item"]["error"] == "bad audio"
