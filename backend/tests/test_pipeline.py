"""Offline tests: no AWS calls. Run with:  pytest -q  (from backend/)"""
import json
import subprocess
from pathlib import Path

import pytest

from andaaz import agent as agent_mod, media
from andaaz.agent import Session, build_tools
from andaaz.transcript import Segment, find_vague, parse_transcribe_json

SAMPLE = Path(__file__).resolve().parents[2] / "samples" / "sample_transcript.json"


@pytest.fixture(scope="session")
def video(tmp_path_factory):
    path = tmp_path_factory.mktemp("v") / "test.mov"   # .mov on purpose (iPhone format)
    subprocess.run([media.ffmpeg_exe(), "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=15",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-t", "12", "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
                   check=True, capture_output=True)
    return path


def test_parse_sample():
    segs = parse_transcribe_json(json.loads(SAMPLE.read_text(encoding="utf-8")))
    assert len(segs) == 11
    assert segs[0].start == 2.0 and "हलवा" in segs[0].text
    assert segs[5].language == "en-IN"


def test_vague_detection():
    segs = parse_transcribe_json(json.loads(SAMPLE.read_text(encoding="utf-8")))
    starts = [v["start"] for v in find_vague(segs)]
    assert 14.0 in starts and 78.0 in starts and 68.0 in starts
    assert not find_vague([Segment(0, 1, "गाजर बराबर करो")])  # no false hit on "रा"


def test_media(video, tmp_path):
    assert 11 < media.video_duration(video) < 13
    audio = media.extract_audio(video, tmp_path / "a.flac")
    assert audio.stat().st_size > 1000
    frames = media.extract_frames_around(video, 6.0, tmp_path / "f", duration=12)
    assert len(frames) == 3
    assert media.extract_frames_around(video, 11.8, tmp_path / "g", duration=12)  # clipped at end


def test_tools(video, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(agent_mod.vision, "ask_about_frames",
                        lambda frames, q, ctx="": calls.append((len(frames), q, ctx)) or "About 2 tbsp ghee.")
    segs = [Segment(4, 8, "थोड़ा सा घी डालो, बस इतना")]
    s = Session(video_path=video, segments=segs, work_dir=tmp_path, duration=12)
    find_vague_moments, look_at_moment, save_recipe = build_tools(s)

    assert "इतना" in find_vague_moments()
    assert look_at_moment(seconds=6.0, question="How much ghee?") == "About 2 tbsp ghee."
    assert calls[0][0] == 3 and "घी" in calls[0][2]
    assert s.evidence and Path(s.evidence[0]["frame"]).exists()

    assert "validation" in save_recipe(recipe_json=json.dumps({"title": "x"}))
    assert "Invalid JSON" in save_recipe(recipe_json="{nope")
    good = json.loads((Path(__file__).resolve().parents[2] / "frontend" / "sample-result.json").read_text(encoding="utf-8"))["recipe"]
    assert save_recipe(recipe_json=json.dumps(good, ensure_ascii=False)) == "Saved."
    assert s.recipe["steps"][0]["number"] == 1
    # end times get filled so every step is a playable clip
    good["steps"][0]["end_seconds"] = None
    good["steps"] = list(reversed(good["steps"]))
    assert save_recipe(recipe_json=json.dumps(good, ensure_ascii=False)) == "Saved."
    st = s.recipe["steps"]
    assert [x["number"] for x in st] == list(range(1, len(st) + 1))
    assert st[0]["end_seconds"] == st[1]["start_seconds"]
    assert all(x["end_seconds"] > x["start_seconds"] for x in st)


def test_run_agent_cover(video, tmp_path, monkeypatch):
    """run_agent wiring with the model call stubbed: cover frame gets extracted."""
    class FakeAgent:
        def __init__(self, tools, **kw):
            self.save = {t.tool_name: t for t in tools}["save_recipe"]
        def __call__(self, prompt):
            r = {"title": "T", "description": "d", "ingredients": [], "cover_seconds": 10.0,
                 "steps": [{"number": 1, "instruction": "x", "start_seconds": 1}]}
            return self.save(recipe_json=json.dumps(r))
    monkeypatch.setattr(agent_mod, "Agent", lambda **kw: FakeAgent(**kw))
    monkeypatch.setattr(agent_mod.config, "BEDROCK_MODEL_ID", "dummy")
    s = Session(video_path=video, segments=[Segment(0, 1, "hi")], work_dir=tmp_path)
    out = agent_mod.run_agent(s)
    assert Path(out["cover"]).exists() and out["recipe"]["steps"][0]["end_seconds"] >= 4


def test_agent_builds(monkeypatch, tmp_path, video):
    """The Strands Agent accepts our tools (no model call)."""
    from strands import Agent
    s = Session(video_path=video, segments=[], work_dir=tmp_path)
    a = Agent(model=agent_mod.BedrockModel(model_id="dummy", region_name="ap-south-1"),
              tools=build_tools(s), callback_handler=None)
    assert set(a.tool_names) == {"find_vague_moments", "look_at_moment", "save_recipe"}
    spec = {t["name"]: t for t in a.tool_registry.get_all_tools_config().values()}
    assert "seconds" in json.dumps(spec["look_at_moment"])
