# Andaaz Se 🥕

**Record dadi cooking. Get a recipe a first-timer can actually follow.**

She says *"थोड़ा सा घी, बस इतना"* and shows the rest with her hands. Andaaz Se listens to what she
says (Amazon Transcribe, Hindi + English), and a Strands agent on Amazon Bedrock **looks at the video
at the vague moments** to work out what "itna" means, then writes a recipe in cups and spoons that
keeps her cues ("carrots turn deeper orange, raw smell gone").

Built for WeMakeDevs **Winter Hacks** (Bharat Builds Tour, AWS).

**Live:** https://main.da9enwtiy0wbo.amplifyapp.com · **Finished recipe:** [/?demo](https://main.da9enwtiy0wbo.amplifyapp.com/?demo)
· **Write-up and demo script:** [SUBMISSION.md](SUBMISSION.md)

> **Status:** the whole stack is deployed (ap-south-1) and the site is live; uploads reach S3 and start the
> pipeline. Our AWS account is on the Free plan, which blocks Amazon Transcribe and Bedrock, so live runs stop
> at transcription. On an account with both enabled, `sam deploy` runs end to end with no code changes.

## Features

- **Video → recipe:** Transcribe (Hindi + English) + a Strands agent on Bedrock that *looks at the
  video* wherever she was vague, then writes amounts marked **said / seen / estimated**.
- **Live "watch the agent work" feed** while it processes ("Looking at 0:16: how much ghee?").
- **Cook mode:** full-screen, one step at a time, with dadi's clip for that step looping beside it,
  one-tap timers (beep + notification), read-aloud, and **hands-free voice control**
  ("next" / "aage", "back" / "peeche", "repeat", "timer"), so you don't touch the phone with messy hands. Ask
  out loud too: **"Dadi, can I use jaggery?"** → the answer is read aloud and her clip jumps to the moment
  she talks about it. Keeps the screen awake.
- **Ask Dadi:** ask questions about the recipe; answers come from her transcript and link to the
  exact moment in the video ([01:18] → jumps there).
- **½× / 1× / 2× scaling**, ingredient checklist, family corrections, **share on WhatsApp**, print.
- **"Dadi's andaaz, decoded":** the top of every recipe shows her exact words next to the
  measurement the agent settled on and the video frame that proves it
  (*"थोड़ा सा घी, बस इतना" → 2 tbsp ghee · 👀 0:16*). Tap one to watch that moment.
- **"What she said ↔ what the agent looked at" timeline:** under the video, her speech (vague phrases
  in orange), the recipe steps, and every 👀 where the agent checked a frame, joined to the phrase that
  made it look. Tap any of them to see her words (vague parts highlighted) next to what the agent saw.
- **हिंदी / English:** one tap translates the whole recipe into Hindi with Bedrock (cached in
  DynamoDB; amounts, timestamps and her own words are never touched). Read-aloud and hands-free
  cook mode switch to Hindi too ("आगे", "पीछे", "दोबारा").
- **Recipe card image:** a 1080×1350 card (cover, decoded amounts, ingredients, method) for
  WhatsApp status or the family group, shared through the phone's share sheet.
- **Family recipe book** on the home page, with cover photos picked by the agent.

## How it works

```
Browser (Amplify Hosting)
   │  POST /recipes → presigned URL, PUT video straight to S3
   │  POST /recipes/{id}/ask → "Ask Dadi" (Bedrock, grounded in her transcript)
   │  POST /recipes/{id}/translate → Hindi recipe (Bedrock, cached)
   ▼
S3 uploads/<id>/video.mov ──► StartFunction (Lambda, container w/ ffmpeg)
                                 extract audio → Amazon Transcribe (hi-IN + en-IN)
                                         │
              EventBridge "Transcribe Job State Change"
                                         ▼
                              ProcessFunction (Lambda, container)
                              Strands Agent on Bedrock with tools:
                                • find_vague_moments  – "thoda sa", "jab tak…", "andaaz se"
                                • look_at_moment      – grabs frames → Bedrock vision model
                                • save_recipe         – validates against the recipe schema
                                         │
                                 DynamoDB (status + recipe), S3 frames/
                                         ▼
Browser polls GET /recipes/{id} → recipe card + video; click a step to jump to it
```

| Piece | Where |
|---|---|
| Agent, tools, prompt | `backend/andaaz/agent.py` |
| Frame → Bedrock vision call | `backend/andaaz/vision.py` |
| Transcript parsing + vague-phrase detection | `backend/andaaz/transcript.py` |
| Recipe schema (what the UI renders) | `backend/andaaz/schema.py` |
| Lambda handlers | `backend/andaaz/worker.py`, `api/app.py` |
| Infra (SAM) | `template.yaml` |
| Frontend (no build step) | `frontend/` |

## 1. Set up (everyone, 5 min)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pytest "moto[s3,dynamodb]"
pytest -q                      # 13 tests, all offline, no AWS needed
```

Frontend without any backend: from the repo root run `python -m http.server 8000`, then open
<http://localhost:8000/frontend/?demo>.

## 2. Pick the Bedrock model

The agent and the frame-reader both need a **vision-capable** model enabled for your region.
In the Bedrock console (region `ap-south-1`) → Model catalog, choose one that accepts images (a recent
Claude Sonnet/Haiku or Amazon Nova Pro/Lite) and copy its **cross-region inference profile id**
(in Mumbai these usually start with `apac.`). Then:

```bash
export AWS_REGION=ap-south-1
export BEDROCK_MODEL_ID=<that id>
# optional: cheaper model only for frames
# export VISION_MODEL_ID=<id>
```

## 3. Run the pipeline locally (fastest loop for prompt work)

```bash
cd backend
# needs any S3 bucket in ap-south-1 for Transcribe to read from
python -m andaaz.cli ~/Videos/dadi.mov --bucket <your-bucket>
# writes out/dadi/transcript.json + result.json + frames

# then iterate on the prompt WITHOUT re-transcribing:
python -m andaaz.cli ~/Videos/dadi.mov --transcript out/dadi/transcript.json

# just see what Transcribe heard and which moments look vague (no Bedrock calls):
python -m andaaz.cli ~/Videos/dadi.mov --transcript out/dadi/transcript.json --transcript-only
```

View it: from the repo root run `python -m http.server 8000` and open
`http://localhost:8000/frontend/?file=../backend/out/dadi/result.json`.

## 4. Deploy to AWS

Needs AWS SAM CLI and Docker (or Finch) for the container image.

```bash
sam build
sam deploy --guided
#   Stack name: andaaz-se     Region: ap-south-1
#   BedrockModelId: <your id>  (others: defaults)
#   Allow SAM to create IAM roles: Y   Create managed ECR repos: Y
```

Copy the `ApiUrl` output into `frontend/config.js`:

```js
window.ANDAAZ_API = "https://xxxx.execute-api.ap-south-1.amazonaws.com";
```

Then host `frontend/`: **Amplify console → Create app → Deploy without Git → drag in a zip of
the `frontend` folder**, or connect the GitHub repo (the included `amplify.yml` serves `frontend/`).

Check the logs if something stalls: `sam logs -n ProcessFunction --stack-name andaaz-se --tail`.

## Splitting the work (3 people)

- **Agent + prompt (Bedrock person):** `agent.py`, `vision.py`. Use the CLI with `--transcript`
  to iterate. Goal: amounts that are right, and cues that sound like dadi.
- **AWS + pipeline:** `sam deploy`, Amplify, IAM, Transcribe language settings
  (`TranscribeLanguages` parameter; try `hi-IN` alone if Hinglish identification is worse).
- **Frontend + story:** `frontend/`, record dadi (good light, phone propped up, show the kadhai
  and her hands), demo video, write-up.

## Recording tips (this decides the quality)

- Film from above/side so the **pan and her hands are both in frame**.
- Ask her to narrate as usual. Don't make her measure; the point is the andaaz.
- Keep it to ~5-10 min of the key moments (you can cut the 40-minute simmer).
- Landscape or portrait both work; `.mov` from iPhones is fine (we convert the audio).

## 3-minute demo video plan

The judges only see the video, so script it:

1. **0:00-0:20 · The problem.** Dadi in the kitchen: "थोड़ा सा घी, बस इतना". Text on screen: *"How much is itna?"*
2. **0:20-0:45 · Upload.** Drop the video in, show the live feed: Transcribe, then the agent
   "Looking at 0:16: How much ghee is she pouring?"
3. **0:45-1:30 · The recipe.** Said/seen/estimated badges, a step's frame, click ▶ to jump to her
   doing it, the "Look for" cues, scale to 2×.
4. **1:30-2:15 · Cook mode.** Someone actually cooking with the phone propped up: say "next",
   the clip loops, start a timer, it beeps.
5. **2:15-2:35 · Ask Dadi.** "Can I use jaggery?" Answer with a [timestamp] → jumps to her.
6. **2:35-3:00 · Built on AWS.** The architecture diagram above for 15 seconds (S3, Transcribe,
   EventBridge, Lambda, Strands + Bedrock, DynamoDB, API Gateway, Amplify), then WhatsApp share + the recipe book.

## Known limits / next steps

- One video per recipe; long videos (>15 min) may hit the Lambda timeout.
  Trim first, or move ProcessFunction to Step Functions.
- No auth: anyone with the link can view a recipe id. Add Cognito if time allows.
- Vision estimates are estimates. The UI marks them and lets the family correct amounts
  (`PUT /recipes/{id}`).
