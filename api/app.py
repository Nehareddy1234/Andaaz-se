"""HTTP API (API Gateway HTTP API -> this Lambda). Only boto3, so it deploys as a tiny zip.

POST /recipes            {filename, contentType} -> {id, uploadUrl}   (browser PUTs the video there)
GET  /recipes            recent recipes (for a gallery)
GET  /recipes/{id}       status + result, with short-lived URLs for the video and frames
PUT  /recipes/{id}       {recipe} -> save the user's corrections
POST /recipes/{id}/ask   {question, history} -> "Ask Dadi": answer grounded in her transcript
POST /recipes/{id}/translate {lang: "hi"} -> the recipe in Hindi (cached; cleared when edited)
"""
import json
import os
import re
import time
import uuid

import boto3
from botocore.config import Config

BUCKET = os.environ["BUCKET"]
REGION = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "ap-south-1"
# Sign URLs on the regional endpoint: a new bucket answers the global one with a 307 redirect,
# and browsers won't follow that for a presigned PUT (the upload just fails).
s3 = boto3.client("s3", region_name=REGION, endpoint_url=f"https://s3.{REGION}.amazonaws.com",
                  config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
bedrock = boto3.client("bedrock-runtime")
MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "")
table = boto3.resource("dynamodb").Table(os.environ["TABLE"])
ALLOWED_EXT = {"mp4", "mov", "m4v", "webm", "mkv", "3gp"}
URL_TTL = 3600


def _resp(code, body):
    return {"statusCode": code, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body, ensure_ascii=False, default=str)}


def _url(key):
    return s3.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key},
                                     ExpiresIn=URL_TTL)


def create(event):
    body = json.loads(event.get("body") or "{}")
    ext = (body.get("filename", "video.mp4").rsplit(".", 1)[-1] or "mp4").lower()
    if ext not in ALLOWED_EXT:
        return _resp(400, {"error": f"Unsupported file type .{ext}"})
    content_type = body.get("contentType") or "video/mp4"
    rid = uuid.uuid4().hex[:12]
    key = f"uploads/{rid}/video.{ext}"
    table.put_item(Item={"id": rid, "status": "uploading", "video_key": key,
                         "title": (body.get("title") or "")[:120], "created_at": int(time.time())})
    upload_url = s3.generate_presigned_url(
        "put_object", Params={"Bucket": BUCKET, "Key": key, "ContentType": content_type},
        ExpiresIn=URL_TTL)
    return _resp(200, {"id": rid, "uploadUrl": upload_url, "contentType": content_type})


def get_one(rid):
    item = table.get_item(Key={"id": rid}).get("Item")
    if not item:
        return _resp(404, {"error": "Not found"})
    out = {k: item.get(k) for k in ("id", "status", "progress", "error", "title", "created_at")}
    out["log"] = [{"t": int(e.get("t", 0)), "msg": e.get("msg", "")} for e in item.get("log", [])]
    if item.get("video_key"):
        out["videoUrl"] = _url(item["video_key"])
    if item.get("result_json"):
        result = json.loads(item["result_json"])
        if result.get("cover"):
            result["coverUrl"] = _url(result["cover"])
        for ev in result.get("evidence", []):
            if ev.get("frame"):
                ev["frameUrl"] = _url(ev["frame"])
        out["result"] = result
    return _resp(200, out)


def list_recent():
    """The family recipe book: finished recipes, newest first."""
    items = table.scan(ProjectionExpression="id, #s, title, recipe_title, cover_key, created_at",
                       ExpressionAttributeNames={"#s": "status"}).get("Items", [])
    items = [i for i in items if i.get("status") == "ready"]
    items = sorted(items, key=lambda i: i.get("created_at", 0), reverse=True)[:30]
    return _resp(200, [{"id": i["id"], "title": i.get("recipe_title") or i.get("title") or "Untitled",
                        "coverUrl": _url(i["cover_key"]) if i.get("cover_key") else None,
                        "created_at": i.get("created_at")} for i in items])


ASK_SYSTEM = """You are "Ask Dadi", helping someone cook a family recipe that was recorded from their \
grandmother on video. You get her transcript (timestamped) and the written recipe.
Rules:
- Answer in the language and style of the question (English, Hindi or Hinglish). Be warm and short: under 120 words.
- When the answer comes from something she said or did, cite the moment as [mm:ss] so the app can jump there.
- If she never covered it, say so plainly ("Dadi didn't mention this") and then give sensible general \
cooking advice, clearly marked as general advice.
- Don't make up things she said. Safety first: flag anything about burns, hot oil or food safety."""


def ask(rid, event):
    if not MODEL_ID:
        return _resp(503, {"error": "Ask Dadi isn't configured (BEDROCK_MODEL_ID)"})
    body = json.loads(event.get("body") or "{}")
    question = (body.get("question") or "").strip()[:500]
    if not question:
        return _resp(400, {"error": "Ask a question"})
    item = table.get_item(Key={"id": rid}).get("Item")
    if not item or not item.get("result_json"):
        return _resp(404, {"error": "Recipe not ready"})
    result = json.loads(item["result_json"])
    lines = []
    for seg in result.get("transcript", []):
        m, s = divmod(int(seg.get("start", 0)), 60)
        lines.append(f"[{m:02d}:{s:02d}] {seg.get('text', '')}")
    context = ("TRANSCRIPT:\n" + "\n".join(lines)[:12000] +
               "\n\nRECIPE JSON:\n" + json.dumps(result.get("recipe", {}), ensure_ascii=False)[:12000])
    messages = [{"role": "user", "content": [{"text": context}]},
                {"role": "assistant", "content": [{"text": "Got it. Ask me anything about this recipe."}]}]
    for turn in (body.get("history") or [])[-6:]:
        if turn.get("q") and turn.get("a"):
            messages.append({"role": "user", "content": [{"text": str(turn["q"])[:500]}]})
            messages.append({"role": "assistant", "content": [{"text": str(turn["a"])[:1500]}]})
    messages.append({"role": "user", "content": [{"text": question}]})
    resp = bedrock.converse(modelId=MODEL_ID, system=[{"text": ASK_SYSTEM}], messages=messages,
                            inferenceConfig={"maxTokens": 400, "temperature": 0.3})
    answer = " ".join(p.get("text", "") for p in resp["output"]["message"]["content"]).strip()
    return _resp(200, {"answer": answer})


TRANSLATE_SYSTEM = """You translate a family recipe JSON into simple, warm Hindi (Devanagari) that a young \
home cook in India reads easily. Return ONLY the JSON, same keys, same array lengths, same order.
Translate these text fields: title, description, servings, total_time, done_looks_like, tips[], \
ingredients[].name, ingredients[].unit, ingredients[].note, steps[].instruction, steps[].visual_cue.
Keep exactly as given: every number, amount, timestamp, source, confidence, estimated, said_as, dadi_says, \
title_local, name_local. Use everyday kitchen words people actually say (कड़ाही, तड़का, कटोरी, चम्मच, घी); \
keep common English words like "cup" or "tbsp" if they are clearer in Devanagari form (कप, बड़ा चम्मच)."""

TEXT_KEYS = {"recipe": ("title", "description", "servings", "total_time", "done_looks_like"),
             "ingredients": ("name", "unit", "note"), "steps": ("instruction", "visual_cue")}


def _merge_translation(orig, tr):
    """Take only translated text from the model; numbers, timestamps and her own words stay original."""
    out = json.loads(json.dumps(orig))
    for k in TEXT_KEYS["recipe"]:
        if isinstance(tr.get(k), str) and orig.get(k):
            out[k] = tr[k]
    for part in ("ingredients", "steps"):
        src, dst = orig.get(part) or [], tr.get(part) or []
        if len(src) != len(dst):
            raise ValueError(f"{part} count changed")
        for o, t in zip(out[part], dst):
            for k in TEXT_KEYS[part]:
                if isinstance(t.get(k), str) and o.get(k):
                    o[k] = t[k]
    tips = tr.get("tips")
    if isinstance(tips, list) and len(tips) == len(orig.get("tips") or []):
        out["tips"] = [str(t) for t in tips]
    return out


def translate(rid, event):
    """POST /recipes/{id}/translate {lang: "hi"} -> the recipe in Hindi, cached in DynamoDB."""
    body = json.loads(event.get("body") or "{}")
    if body.get("lang", "hi") != "hi":
        return _resp(400, {"error": "Only Hindi (hi) is supported"})
    item = table.get_item(Key={"id": rid}).get("Item")
    if not item or not item.get("result_json"):
        return _resp(404, {"error": "Recipe not ready"})
    if item.get("recipe_hi"):
        return _resp(200, {"lang": "hi", "recipe": json.loads(item["recipe_hi"]), "cached": True})
    if not MODEL_ID:
        return _resp(503, {"error": "Translation isn't configured (BEDROCK_MODEL_ID)"})
    recipe = json.loads(item["result_json"]).get("recipe", {})
    resp = bedrock.converse(modelId=MODEL_ID, system=[{"text": TRANSLATE_SYSTEM}],
                            messages=[{"role": "user", "content": [{"text": json.dumps(recipe, ensure_ascii=False)}]}],
                            inferenceConfig={"maxTokens": 4000, "temperature": 0})
    text = " ".join(p.get("text", "") for p in resp["output"]["message"]["content"])
    m = re.search(r"\{.*\}", text, re.S)
    try:
        merged = _merge_translation(recipe, json.loads(m.group(0) if m else text))
    except (ValueError, AttributeError) as e:
        print("translate failed", repr(e))
        return _resp(502, {"error": "Couldn't translate this recipe, try again"})
    table.update_item(Key={"id": rid}, UpdateExpression="SET recipe_hi = :r",
                      ExpressionAttributeValues={":r": json.dumps(merged, ensure_ascii=False)})
    return _resp(200, {"lang": "hi", "recipe": merged, "cached": False})


def save_edits(rid, event):
    body = json.loads(event.get("body") or "{}")
    item = table.get_item(Key={"id": rid}).get("Item")
    if not item or not item.get("result_json"):
        return _resp(404, {"error": "Nothing to edit yet"})
    result = json.loads(item["result_json"])
    if "recipe" in body:
        result["recipe"] = body["recipe"]
    table.update_item(Key={"id": rid}, UpdateExpression="SET result_json = :r, edited_at = :t REMOVE recipe_hi",
                      ExpressionAttributeValues={":r": json.dumps(result, ensure_ascii=False),
                                                 ":t": int(time.time())})
    return _resp(200, {"ok": True})


def handler(event, _context):
    route = event.get("routeKey", "")
    rid = (event.get("pathParameters") or {}).get("id", "")
    if rid and not re.fullmatch(r"[a-z0-9-]{1,40}", rid):
        return _resp(400, {"error": "Bad id"})
    try:
        if route == "POST /recipes":
            return create(event)
        if route == "GET /recipes":
            return list_recent()
        if route == "GET /recipes/{id}":
            return get_one(rid)
        if route == "PUT /recipes/{id}":
            return save_edits(rid, event)
        if route == "POST /recipes/{id}/ask":
            return ask(rid, event)
        if route == "POST /recipes/{id}/translate":
            return translate(rid, event)
        return _resp(404, {"error": f"No route {route}"})
    except Exception as e:  # noqa: BLE001
        print("error", repr(e))
        return _resp(500, {"error": "Server error"})
