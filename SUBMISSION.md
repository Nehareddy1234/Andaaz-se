# Andaaz Se · Winter Hacks submission

**Live site:** https://main.da9enwtiy0wbo.amplifyapp.com · **Finished recipe:** https://main.da9enwtiy0wbo.amplifyapp.com/?demo
**Code:** https://github.com/Nehareddy1234/Andaaz-se

---

## Write-up (paste into the form / Builder Center blog)

### Andaaz Se: dadi's winter recipes, written down for the first-timer

Every winter, the gajar ka halwa comes out. Dadi makes it the way she always has, and when you ask
how much ghee, she says *"थोड़ा सा, बस इतना"* and shows you with her hand. The recipe lives in her
andaaz (her instinct), and it's gone the day nobody is standing next to her.

**Andaaz Se** turns a phone video of her cooking into a recipe a first-time cook can actually follow:
cups and spoons, in order, with her cues kept ("carrots turn a deeper orange and the raw smell is gone").

**Who it's for:** the grandchild in a hostel or a new city who wants to make dadi's halwa this winter,
and the family who wants her recipes saved before the season ends.

### The hard part: lining up what she says with what she does

The microphone hears *"thoda sa ghee, bas itna"*. It can't hear the pour. So Andaaz Se doesn't treat
the video as one blob. It listens first, then looks only where she was vague:

1. **Amazon Transcribe** (Hindi + English, timestamped) turns her running commentary into text.
2. A **Strands agent on Amazon Bedrock** reads the transcript and calls its tools:
   - `find_vague_moments`: finds "थोड़ा सा", "इतना", "अंदाज़ से", "जब तक…", "मुट्ठी", "चुटकी" and their timestamps.
   - `look_at_moment`: grabs frames from the video at that moment and asks a vision model a specific question
     ("How much ghee is she pouring, in tablespoons?").
   - `save_recipe`: validates the recipe against a schema and makes the agent retry until it's right.
3. Every amount is marked honestly: **said** (she gave a number), **seen** (read from the video) or
   **estimated** (best guess, adjust to taste), and the family can correct it.

### What you can do with it

- **Dadi's andaaz, decoded:** her exact words next to the measurement and the video frame that proves it
  ("थोड़ा सा घी, बस इतना" → **2 tbsp** ghee · 👀 0:16).
- **What she said ↔ what the agent looked at:** a timeline under the video joining each vague phrase to the
  moment the agent checked the frames.
- **Cook mode:** one step at a time, her clip for that step looping beside it, one-tap timers, read-aloud,
  hands-free voice control ("next" / "आगे") and **voice Ask Dadi** ("Dadi, can I use jaggery?").
- **Ask Dadi:** answers grounded in her transcript, with links that jump to the exact moment in the video.
- **हिंदी / English:** the whole recipe in Hindi in one tap, without ever changing an amount or her words.
- **Recipe card image** for WhatsApp, ½× / 1× / 2× scaling, ingredient checklist, family recipe book.

### Built on AWS

| Piece | AWS |
|---|---|
| Agent and tools | **Strands Agents** (AWS open source) + **Amazon Bedrock** (Amazon Nova Pro, text + vision) |
| Listening | **Amazon Transcribe** (hi-IN + en-IN language identification) |
| Video, frames, covers | **Amazon S3** (browser uploads straight to S3 with presigned URLs) |
| Pipeline | **AWS Lambda** (container image with ffmpeg) + **Amazon EventBridge** (Transcribe job finished → agent) |
| API | **Amazon API Gateway** (HTTP API) + **Lambda** |
| Recipes, progress feed, translations | **Amazon DynamoDB** |
| Website | **AWS Amplify Hosting** |
| Infra as code | **AWS SAM** (`template.yaml`) |

### Honest status

Everything above is deployed to AWS (ap-south-1) and the website is live. Uploads reach S3 and trigger the
pipeline. Our AWS account is on the **Free plan**, which doesn't allow Amazon Transcribe or Bedrock, and
we couldn't upgrade it during the event. So the live upload stops at "start transcription" with a clear
message, and the finished recipe on the site comes from our pipeline's output format
(`frontend/sample-result.json`). On an AWS account with Bedrock and Transcribe enabled, `sam deploy`
runs the whole thing end to end with no code changes. The backend has 13 offline tests (`pytest -q`).

### What's next

Step Functions for videos longer than 15 minutes, Cognito so each family has a private recipe book,
and more languages (Tamil, Telugu, Bengali) for both listening and the written recipe.

---

## 3-minute demo video script (demo-only version)

Record the screen at the live site. Use real kitchen footage wherever you have it.

| Time | Show | Say |
|---|---|---|
| 0:00–0:20 | Dadi (or any elder) in the kitchen, hand pouring ghee. Text on screen: *"How much is itna?"* | "Every winter dadi makes gajar ka halwa. Ask her how much ghee and she says 'thoda sa, bas itna' and shows you. That recipe disappears with her." |
| 0:20–0:40 | Home page → **See a finished recipe first** | "Andaaz Se turns a video of her cooking into a recipe a first-timer can follow." |
| 0:40–1:15 | **Dadi's andaaz, decoded** cards, then the **said ↔ looked timeline**: tap 👀 0:16 | "The hard part is lining up what she says with what she does. Our Strands agent listens first, finds every 'thoda sa', and only then looks at the video at that moment. Here, 'bas itna' becomes 2 tablespoons, and you can see the frame it read." |
| 1:15–1:35 | Badges said / seen / estimated, scale to 2×, tap an amount to correct it | "Every amount says where it came from, so you know what to trust and what to taste." |
| 1:35–2:05 | **Start cooking**: next step, timer, Hands-free, say "next" | "In the kitchen your hands are messy, so cook mode runs on your voice. Her clip for each step loops beside it." |
| 2:05–2:20 | **हिंदी** toggle, then **Recipe card** | "One tap for Hindi, and a recipe card for the family WhatsApp group." |
| 2:20–2:50 | Architecture table / `template.yaml` / `agent.py` tools | "Built on AWS: S3 for the video, Transcribe for Hindi and English, a Strands agent on Bedrock with three tools, Lambda and EventBridge for the pipeline, DynamoDB, API Gateway, and Amplify. All deployed with SAM." |
| 2:50–3:00 | Back to dadi / the finished halwa | "Her andaaz, written down. Before the winter ends." |

Optional, 10 seconds: show the honest status line ("our account's Free plan blocks Transcribe and Bedrock, so the live run stops here") if you upload a video in the recording.

---

## Before midnight IST checklist

- [ ] Demo video ≤ 3 minutes, uploaded (YouTube unlisted is fine)
- [ ] Form: repo link, live link, write-up (above), video link
- [ ] Student verification on AWS Builder Center (about 2 minutes, mandatory)
- [ ] Builder Center profile picture + bio; post the write-up as a blog in the WeMakeDevs space
- [ ] After the event: remove the broad IAM permissions from the `antigrav` user
