# AI features

Each folder is one AI feature, in plain Python, that you can run and test on its own: no web app, no database.
Build or change a feature here first, then connect it to the backend and the UI.

## Setup (once)

From the project root:

```bash
python3 -m venv ai/.venv
ai/.venv/bin/pip install -e "./ai[all]"     # or [aws] / [face] for only part of it
```

Run every AI test (needs no packages; the face model tests are skipped without mediapipe):

```bash
python -m unittest discover -s ai -t .
```

Check that answer scoring agrees with people (compares the scorer with human ratings in
`answer_scoring/evals/dataset.jsonl`; add `--model <bedrock id>` for real Claude):

```bash
python -m ai.answer_scoring.evals.run_eval
```

The dataset starts with made-up example ratings. Replace them with real ratings from your subject experts, then run
the eval before and after every change to the model or the prompt.

## Run as a service

The same features can run behind a small HTTP API (`ai/service/`), which is how Docker and production use them:

```bash
AI_SERVICE_TOKEN=<32+ random characters> ai/.venv/bin/python -m ai.service --port 8100
curl http://127.0.0.1:8100/health
curl -H "Authorization: Bearer <token>" http://127.0.0.1:8100/ready      # which models are set up
```

Endpoints: `/v1/score`, `/v1/questions/knowledge`, `/first`, `/next`, `/v1/voice`, `/v1/transcribe/start` and
`/v1/transcribe/{session}/{turn}`. Every request except `/health` needs the token. Request sizes and a per-caller rate
limit are enforced, and the logs never contain candidate text. The backend uses it when `AI_SERVICE_URL` is set
(see `backend/app/ai_client.py` and the README section "The AI service").

## Built

| # | Feature | Folder | AI used | Try it | Connected to |
|---|---|---|---|---|---|
| 1 | Answer scoring: rate an answer 0 to 10 against its rubric, with a reason and quotes | `answer_scoring/` (`scorer.py`) | Claude on Amazon Bedrock. Without a model: a labelled placeholder heuristic | `python -m ai.answer_scoring.try_it` | Backend: `core/scorecard_service.py`. UI: scorecard page |
| 2 | Evidence check: every quote the model gives must really be in the answer | `answer_scoring/` (`evidence.py`) | None (checks the AI's output) | Part of feature 1's try it | Backend: `core/scorecard_service.py` |
| 3 | Question writer: Claude writes the knowledge round (multiple choice + theory) and each scenario question for one role, judging the last answer: a strong one gets a harder question (any topic), a weak one a question at the same level (often on another topic), and no answer a fresh question on a different topic | `question_writer/` (`writer.py`) | Claude on Amazon Bedrock. Without a model, adaptive mode is not offered | `python -m ai.question_writer.try_it --fake` (or `--model <id>`) | Backend: `core/adaptive.py` (converts to its Question) and `core/adaptive_flow.py`. UI: adaptive invitations |
| 4 | Face and gaze: count faces and tell whether the candidate looks at the screen | `face_gaze/` | MediaPipe Face Landmarker (478 face points) | `python -m ai.face_gaze.try_it --webcam` or `--image photo.jpg` | **Not yet.** The live app runs the browser version, `frontend/lib/faceDetector.ts` and `gaze.ts` (same logic and numbers) |
| 5 | Interviewer voice: question text to speech | `voice/` (`polly.py`) | Amazon Polly neural voices | `python -m ai.voice.try_it` | Backend: `main.py` (when `VOICE_BACKEND=polly`). UI: interview page |
| 6 | Speech to text: words from a recorded answer the browser did not hear | `speech_to_text/` (`transcribe.py`) | Amazon Transcribe | `python -m ai.speech_to_text.try_it --file a.webm --bucket <bucket>` | Backend: `transcribe.py` (when `TRANSCRIBE_ENABLED=true`) |
| 7 | Open-source interviewer voice (Kokoro) with humanising pauses and instant acknowledgements | `tts/` | Kokoro-82M (Apache-2.0) | `python -m ai.tts.try_it` | Backend + UI when `VOICE_PIPELINE=open` |
| 8 | Open-source live listening: Silero VAD + faster-whisper + end-of-answer rules | `listen/` | Silero VAD, faster-whisper `small.en` (MIT) | `python -m ai.listen.try_it --mic` | Backend WebSocket + UI when `VOICE_PIPELINE=open` |
| 9 | Phone, book, laptop or second screen on camera | `objects/` | MediaPipe Object Detector (Apache-2.0) | `python -m ai.objects.try_it --image x.jpg` | Browser (CameraMonitor), logged-only events |
| 10 | Second voice in an answer | `speakers/` | pyannote.audio (MIT, gated weights) | unit tests; needs `HF_TOKEN` | Backend after audio upload, when `SECOND_SPEAKER_ENABLED=true` |
| 11 | Face match / same-person check (OFF by default) | `face_match/` | SFace with YuNet (OpenCV, free; the only face model) | `python -m ai.face_match.try_it --selfie a.jpg --id b.jpg` (install `./ai[facematch]`) | Candidate flow (setup check and periodic camera pictures) when `FACE_MATCH_ENABLED=true`; needs consent and Legal approval |
| 12 | Open LLM switch for scoring and question writing (**not used: Claude only**) | `shared/llm.py` | Bedrock (default, used) or an OpenAI-compatible server (kept for later, settings commented out) | `run_eval --provider openai` | Same as features 1 and 3 |

What each needs to run for real:

- 1 and 3: `BEDROCK_MODEL_ID` (or `--model`), AWS access to Bedrock and `boto3`. Without them scoring uses the placeholder and adaptive mode is off.
- 4: `mediapipe` and `opencv-python`. The model downloads on first use.
- 5 and 6: `boto3` and AWS access to Polly, or to S3 and Transcribe.

## Planned (not built yet)

From the architecture doc (`docs/candidate-screening-architecture.md`). Pick one, build it in a new folder here with a
`try_it.py` and tests, then connect it.

| # | Feature | What it should do | Suggested AI | Doc section |
|---|---|---|---|---|
| 13 | Resume and JD fit | Read a resume and a job description, extract skills, years, seniority and must-haves into a fixed schema, then score and explain the fit | Claude Sonnet, plus an embeddings model | 6 |
| 14 | Smarter resume reading | Today `backend/app/resume.py` finds name, email, phone and skills with patterns, not AI. A model could extract them more reliably | Claude | 6 |
| 15 | Liveness check | Make sure a real person, not a photo, video or deepfake, is in front of the camera | A MediaPipe blink and head-turn challenge | 8.3, 8.6 |
