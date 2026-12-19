"""The recipe the agent must produce. The frontend renders exactly this shape."""
from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field

Source = Literal["said", "seen", "estimated"]
Confidence = Literal["high", "medium", "low"]


class Ingredient(BaseModel):
    name: str = Field(description="English name, e.g. 'carrots (red Delhi gajar)'")
    name_local: Optional[str] = Field(None, description="What dadi called it, e.g. 'gajar'")
    amount: str = Field(description="Standard measure, e.g. '1', '2', '1/2'")
    unit: Optional[str] = Field(None, description="kg, g, cup, tbsp, tsp, pinch, ...")
    source: Source = Field(description="said = she gave a number; seen = read from the video; estimated = best guess")
    said_as: Optional[str] = Field(None, description="Her original words, e.g. 'थोड़ा सा घी'")
    note: Optional[str] = None


class Step(BaseModel):
    number: int
    instruction: str = Field(description="Clear imperative instruction a first-timer can follow")
    start_seconds: float = Field(description="Where this step starts in the video")
    end_seconds: Optional[float] = None
    visual_cue: Optional[str] = Field(None, description="How it should look/smell/sound before moving on")
    dadi_says: Optional[str] = Field(None, description="Short original quote in her words")
    frame_seconds: Optional[float] = Field(None, description="Timestamp of the frame that shows the cue best")
    timer_minutes: Optional[float] = Field(None, description="If the step is a wait (simmer, rest, roast), how long in minutes")
    confidence: Confidence = "high"
    estimated: bool = Field(False, description="True if any amount/cue here was inferred, not stated")


class Recipe(BaseModel):
    title: str
    title_local: Optional[str] = None
    description: str = Field(description="One or two warm sentences: whose recipe, what it is")
    servings: Optional[str] = None
    total_time: Optional[str] = None
    ingredients: list[Ingredient]
    steps: list[Step]
    tips: list[str] = Field(default_factory=list, description="Dadi's tricks worth keeping")
    done_looks_like: Optional[str] = Field(None, description="What the finished dish looks/smells/feels like")
    cover_seconds: Optional[float] = Field(None, description="Timestamp of the best shot of the finished dish (recipe cover photo)")
