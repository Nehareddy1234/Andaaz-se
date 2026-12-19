"""The Strands agent that turns dadi's video into a recipe.

Tools it can use:
  find_vague_moments  -> where she said "thoda sa", "jab tak...", "itna" etc.
  look_at_moment      -> grabs frames at a timestamp and asks a Bedrock vision model
  save_recipe         -> validates the final recipe JSON (the agent retries on errors)
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from pydantic import ValidationError
from strands import Agent, tool
from strands.models import BedrockModel

from . import config, media, vision
from .schema import Recipe
from .transcript import Segment, find_vague, fmt_time, transcript_text

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You turn a recording of an Indian grandmother (dadi/nani) cooking into a recipe \
that a first-time cook can follow without her standing next to them.

You get a timestamped transcript (often Hindi in Devanagari, mixed with English). She rarely \
gives measurements: she says "thoda sa", "itna", "jab tak laal na ho jaye", and shows the rest \
with her hands. Your job is to recover what she means.

How to work:
1. Read the whole transcript and work out the dish, ingredients and the order of steps.
2. Call find_vague_moments to see where she relied on gestures or looks.
3. For each vague moment that matters (amounts, doneness, colour, consistency), call \
look_at_moment with a specific question, e.g. "How much ghee is she pouring, in tablespoons?" \
or "What colour and texture are the carrots right now?". Skip moments that don't change the recipe. \
Also look once near the end to describe the finished dish and choose a cover shot.
4. Write the recipe in clear, warm English:
   - 5 to 12 steps, in video order. Every step gets start_seconds AND end_seconds \
(end = where the next step starts), so the app can loop that clip while someone cooks.
   - Put sensory checks in visual_cue ("carrots turn a deeper orange and look glossy, raw smell gone").
   - Put her own short words in dadi_says, exactly as transcribed.
   - If a step is mostly waiting (simmering, roasting, resting), set timer_minutes. Use what she \
says; if she doesn't say, estimate from typical home cooking and mark estimated=true.
   - Amounts: source="said" if she gave a number, "seen" if you read it from frames, \
"estimated" for guesses; set estimated=true / lower confidence on those steps. Give a usable \
starting amount and say "adjust to taste" in note rather than inventing false precision.
   - Use Indian kitchen terms a young cook knows (kadhai, tadka, katori) and explain any rarer ones.
   - done_looks_like: one sentence on how the finished dish should look and taste.
   - cover_seconds: the timestamp of the best shot of the finished dish.
5. Call save_recipe with the final JSON. If it returns errors, fix them and call it again.
Finish with a one-line summary after save_recipe succeeds."""


@dataclass
class Session:
    video_path: Path
    segments: list[Segment]
    work_dir: Path
    duration: float = 0.0
    looks: int = 0
    evidence: list[dict] = field(default_factory=list)   # frames the agent looked at
    recipe: Optional[dict] = None
    # Called with (local_frame_path, seconds) -> stored key/url; lets Lambda push frames to S3.
    store_frame: Optional[Callable[[Path, float], str]] = None
    progress: Optional[Callable[[str], None]] = None

    def context_around(self, seconds: float, window: float = 6.0) -> str:
        near = [s.text for s in self.segments if s.end >= seconds - window and s.start <= seconds + window]
        return " ".join(near)[:600]


def build_tools(s: Session):
    @tool
    def find_vague_moments() -> str:
        """List transcript moments where she used vague amounts or visual cues
        (thoda sa, itna, jab tak..., rang, andaaz se). Returns JSON with timestamps."""
        if s.progress:
            s.progress("Listening for the 'thoda sa' moments...")
        hits = find_vague(s.segments)
        return json.dumps(hits, ensure_ascii=False) if hits else "No obvious vague phrases found."

    @tool
    def look_at_moment(seconds: float, question: str) -> str:
        """Look at the video around a timestamp and answer a specific visual question.

        Args:
            seconds: Time in the video (seconds) to look at.
            question: What to find out, e.g. "How much sugar is in her hand, in cups?"
        """
        if s.looks >= config.MAX_LOOKS:
            return f"Look budget used up ({config.MAX_LOOKS}). Write the recipe with what you have."
        s.looks += 1
        if s.progress:
            s.progress(f"Looking at {fmt_time(seconds)}: {question}")
        frames = media.extract_frames_around(s.video_path, seconds, s.work_dir / "frames",
                                             duration=s.duration or None)
        answer = vision.ask_about_frames(frames, question, s.context_around(seconds))
        middle = frames[len(frames) // 2] if frames else None
        ref = None
        if middle is not None:
            ref = s.store_frame(middle, seconds) if s.store_frame else str(middle)
        s.evidence.append({"seconds": round(seconds, 2), "question": question,
                           "answer": answer, "frame": ref})
        return answer

    @tool
    def save_recipe(recipe_json: str) -> str:
        """Validate and save the final recipe.

        Args:
            recipe_json: The full recipe as a JSON string with keys title, title_local,
                description, servings, total_time, ingredients[], steps[], tips[].
                ingredients[]: name, name_local, amount, unit, source (said|seen|estimated),
                said_as, note. steps[]: number, instruction, start_seconds, end_seconds,
                visual_cue, dadi_says, frame_seconds, timer_minutes, confidence (high|medium|low),
                estimated. Also done_looks_like and cover_seconds at the top level.
        """
        try:
            data = json.loads(recipe_json)
            recipe = Recipe.model_validate(data)
        except json.JSONDecodeError as e:
            return f"Invalid JSON: {e}. Send valid JSON."
        except ValidationError as e:
            return f"Recipe failed validation, fix and resend:\n{e}"
        # Fill missing end times from the next step so every step is a playable clip.
        steps = sorted(recipe.steps, key=lambda st: st.start_seconds)
        for i, st in enumerate(steps):
            st.number = i + 1
            if st.end_seconds is None or st.end_seconds <= st.start_seconds:
                nxt = steps[i + 1].start_seconds if i + 1 < len(steps) else (s.duration or st.start_seconds + 15)
                st.end_seconds = max(nxt, st.start_seconds + 3)
        recipe.steps = steps
        s.recipe = recipe.model_dump()
        if s.progress:
            s.progress(f"Wrote {len(steps)} steps and {len(recipe.ingredients)} ingredients")
        return "Saved."

    return [find_vague_moments, look_at_moment, save_recipe]


def run_agent(session: Session) -> dict:
    if not session.duration:
        session.duration = media.video_duration(session.video_path)
    model = BedrockModel(model_id=config.require_model(), region_name=config.AWS_REGION,
                         temperature=0.3, max_tokens=8000)
    agent = Agent(model=model, system_prompt=SYSTEM_PROMPT, tools=build_tools(session),
                  callback_handler=None)
    prompt = (f"Video length: {fmt_time(session.duration)}.\n\nTranscript:\n"
              f"{transcript_text(session.segments)}\n\nBuild the recipe.")
    result = agent(prompt)
    if session.recipe is None:  # one nudge if it forgot to call save_recipe
        agent("You haven't called save_recipe successfully yet. Call it now with the full recipe.")
    if session.recipe is None:
        raise RuntimeError(f"Agent did not produce a valid recipe. Last reply: {str(result)[:500]}")
    cover = None
    cover_at = session.recipe.get("cover_seconds")
    if cover_at is None and session.duration:
        cover_at = max(session.duration - 2, 0)
    if cover_at is not None:
        try:
            frame = media.extract_frame(session.video_path, cover_at, session.work_dir / "cover.jpg", width=1080)
            cover = session.store_frame(frame, cover_at) if session.store_frame else str(frame)
        except RuntimeError:
            log.warning("Could not grab cover frame at %s", cover_at)
    return {"recipe": session.recipe, "evidence": session.evidence, "cover": cover,
            "transcript": [seg.to_dict() for seg in session.segments],
            "duration": session.duration}
