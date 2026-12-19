"""API Lambda against moto (fake AWS). Run from backend/: pytest -q"""
import importlib
import json
import sys
from pathlib import Path

import boto3
import pytest

moto = pytest.importorskip("moto")


@pytest.fixture
def api(monkeypatch):
    with moto.mock_aws():
        monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
        monkeypatch.setenv("BUCKET", "test-bucket")
        monkeypatch.setenv("TABLE", "t")
        boto3.client("s3").create_bucket(Bucket="test-bucket", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        boto3.client("dynamodb").create_table(
            TableName="t", BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}])
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api"))
        import app
        importlib.reload(app)
        yield app


def call(app, route, id=None, body=None):
    ev = {"routeKey": route, "pathParameters": {"id": id} if id else None,
          "body": json.dumps(body) if body is not None else None}
    r = app.handler(ev, None)
    return r["statusCode"], json.loads(r["body"])


def test_flow(api):
    code, made = call(api, "POST /recipes", body={"filename": "dadi.MOV", "contentType": "video/quicktime"})
    assert code == 200 and "uploadUrl" in made
    rid = made["id"]
    code, got = call(api, "GET /recipes/{id}", rid)
    assert got["status"] == "uploading" and "videoUrl" in got

    result = {"recipe": {"title": "x"}, "evidence": [{"seconds": 1, "frame": "frames/a.jpg"}]}
    api.table.update_item(Key={"id": rid}, UpdateExpression="SET result_json=:r, #s=:s",
                          ExpressionAttributeNames={"#s": "status"},
                          ExpressionAttributeValues={":r": json.dumps(result), ":s": "ready"})
    code, got = call(api, "GET /recipes/{id}", rid)
    assert got["status"] == "ready" and got["result"]["evidence"][0]["frameUrl"].startswith("https://")

    assert call(api, "PUT /recipes/{id}", rid, {"recipe": {"title": "edited"}})[0] == 200
    assert call(api, "GET /recipes/{id}", rid)[1]["result"]["recipe"]["title"] == "edited"
    assert call(api, "GET /recipes")[1][0]["id"] == rid


def test_book_only_lists_ready(api):
    _, a = call(api, "POST /recipes", body={"filename": "a.mp4", "title": "Halwa"})
    _, b = call(api, "POST /recipes", body={"filename": "b.mp4"})
    api.table.update_item(Key={"id": a["id"]}, UpdateExpression="SET #s=:s, recipe_title=:t",
                          ExpressionAttributeNames={"#s": "status"},
                          ExpressionAttributeValues={":s": "ready", ":t": "Dadi's Gajar ka Halwa"})
    book = call(api, "GET /recipes")[1]
    assert [r["title"] for r in book] == ["Dadi's Gajar ka Halwa"]


def test_ask_dadi(api, monkeypatch):
    _, made = call(api, "POST /recipes", body={"filename": "a.mp4"})
    rid = made["id"]
    assert call(api, "POST /recipes/{id}/ask", rid, {"question": "hi"})[0] == 503  # no model configured
    monkeypatch.setattr(api, "MODEL_ID", "dummy")
    assert call(api, "POST /recipes/{id}/ask", rid, {"question": "hi"})[0] == 404  # not ready yet
    result = {"recipe": {"title": "Halwa"}, "transcript": [{"start": 78.2, "text": "चीनी अंदाज़ से"}],
              "evidence": [], "cover": "frames/x/cover.jpg"}
    api.table.update_item(Key={"id": rid}, UpdateExpression="SET result_json=:r",
                          ExpressionAttributeValues={":r": json.dumps(result, ensure_ascii=False)})
    seen = {}

    class FakeBedrock:
        def converse(self, **kw):
            seen.update(kw)
            return {"output": {"message": {"content": [{"text": "About 3/4 cup [01:18]."}]}}}
    monkeypatch.setattr(api, "bedrock", FakeBedrock())
    code, out = call(api, "POST /recipes/{id}/ask", rid,
                     {"question": "kitni cheeni?", "history": [{"q": "a", "a": "b"}]})
    assert code == 200 and "[01:18]" in out["answer"]
    msgs = seen["messages"]
    assert "[01:18] चीनी" in msgs[0]["content"][0]["text"] and msgs[-1]["content"][0]["text"] == "kitni cheeni?"
    assert len(msgs) == 5  # context, ack, 1 history pair, question
    assert call(api, "GET /recipes/{id}", rid)[1]["result"]["coverUrl"].startswith("https://")


def test_translate_hindi(api, monkeypatch):
    _, made = call(api, "POST /recipes", body={"filename": "a.mp4"})
    rid = made["id"]
    assert call(api, "POST /recipes/{id}/translate", rid, {"lang": "hi"})[0] == 404  # not ready
    recipe = {"title": "Halwa", "description": "Sweet", "tips": ["Stir"],
              "ingredients": [{"name": "sugar", "amount": "3/4", "unit": "cup", "source": "estimated",
                               "said_as": "अंदाज़ से"}],
              "steps": [{"number": 1, "instruction": "Stir", "start_seconds": 5.0, "dadi_says": "चलाओ"}]}
    api.table.update_item(Key={"id": rid}, UpdateExpression="SET result_json=:r",
                          ExpressionAttributeValues={":r": json.dumps({"recipe": recipe}, ensure_ascii=False)})
    assert call(api, "POST /recipes/{id}/translate", rid, {"lang": "hi"})[0] == 503  # no model
    monkeypatch.setattr(api, "MODEL_ID", "dummy")
    # The model tries to change the amount and timestamp too: only text fields may come through.
    fake = {"title": "हलवा", "description": "मीठा", "tips": ["चलाते रहें"],
            "ingredients": [{"name": "चीनी", "amount": "5", "unit": "कप", "source": "said"}],
            "steps": [{"number": 1, "instruction": "चलाएँ", "start_seconds": 99}]}
    calls = []

    class FakeBedrock:
        def converse(self, **kw):
            calls.append(kw)
            return {"output": {"message": {"content": [{"text": "Here: " + json.dumps(fake, ensure_ascii=False)}]}}}
    monkeypatch.setattr(api, "bedrock", FakeBedrock())
    code, out = call(api, "POST /recipes/{id}/translate", rid, {"lang": "hi"})
    hi = out["recipe"]
    assert code == 200 and hi["title"] == "हलवा" and hi["tips"] == ["चलाते रहें"]
    assert hi["ingredients"][0] == {**recipe["ingredients"][0], "name": "चीनी", "unit": "कप"}
    assert hi["steps"][0]["start_seconds"] == 5.0 and hi["steps"][0]["instruction"] == "चलाएँ"
    code, out = call(api, "POST /recipes/{id}/translate", rid, {"lang": "hi"})
    assert out["cached"] and len(calls) == 1
    call(api, "PUT /recipes/{id}", rid, {"recipe": recipe})  # an edit clears the cached translation
    call(api, "POST /recipes/{id}/translate", rid, {"lang": "hi"})
    assert len(calls) == 2
    assert call(api, "POST /recipes/{id}/translate", rid, {"lang": "ta"})[0] == 400


def test_rejects(api):
    assert call(api, "POST /recipes", body={"filename": "x.exe"})[0] == 400
    assert call(api, "GET /recipes/{id}", "../etc")[0] == 400
    assert call(api, "GET /recipes/{id}", "nope")[0] == 404
