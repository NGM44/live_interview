# Live interview

A video call for job interviews. While the two people talk, an observer on the call writes the transcript, follows the candidate's eyes and points out moments that look like outside help: another voice in the room, or an answer that sounds read out. It shows the evidence for each moment. It never scores the candidate.

## Run it with Docker

The only thing to install is [Docker Desktop](https://docs.docker.com/get-started/get-docker/), or Docker Engine with Compose on Linux. Give Docker at least 4 GB of memory and 10 GB of free disk space.

Check that this folder has `agent/models` in it, about 700 MB. If it doesn't, ask whoever gave you the folder for it. The publisher has replaced one of the models since this project was tested, so that one can't be downloaded any more.

1. Open a terminal in this folder and make your settings file:

   ```
   cp .env.example .env
   ```

2. Open `.env` and put a long random text after `OBSERVER_SECRET=`. This prints one: `openssl rand -hex 32`

3. Start it:

   ```
   docker compose up --build
   ```

The first start takes several minutes. When you see `registered worker`, open <http://localhost:3000> in Chrome. Then see [Try an interview](#try-an-interview).

| To | Run |
| --- | --- |
| Stop it | Ctrl+C, or `docker compose down` |
| Start it again | `docker compose up` |
| Use new code | `docker compose up --build` |
| Read the logs | `docker compose logs web livekit observer` |
| Copy the interviews to a folder | `docker compose cp web:/data ./data-copy` |
| Delete all interviews for good | `docker compose down --volumes` |

Interviews, transcripts and clips are kept in a Docker volume, so they survive a restart. Docker doesn't stop the computer from going to sleep, so turn that off before a long call.

If it doesn't work:

- **"port is already allocated" or "address already in use"**: another program uses that port. For port 3000, add `WEB_PORT=3001` to `.env` and open <http://localhost:3001>. Ports 7880, 7881 and 7882 have to be free, so stop whatever uses them, such as `start.sh`.
- **"is not the expected file" while building**: `agent/models` is missing or incomplete. Get the whole folder, as described above, and start again.
- **The page opens but the call doesn't connect**: open it as `localhost` on the same computer. Other computers need [two more things](#interview-someone-on-another-computer).
- **The observer stops during a call**: Docker may have too little memory. Raise it in Docker Desktop under Settings, Resources.

## Run it without Docker

You need [Node 24+](https://nodejs.org), [uv](https://docs.astral.sh/uv) and, on a Mac, `brew install livekit`.

```
./start.sh
```

It creates `.env` by itself, and needs `agent/models` too, as described above. When it says it's ready, open <http://localhost:3000>.

Interviews, transcripts and clips are saved in `data/`. Logs are in `data/logs/`. While it runs, a Mac won't go to sleep.

## Try an interview

- **Hirer**: create an interview, send the candidate the link or read them the short code, and join the call.
- **Candidate**: open the link, or type the code on the first page.

To try both sides alone, open the candidate's link in a private window, wear headphones and mute the interviewer's side while the candidate talks. Both windows hear the same voice, and the observer drops the second copy as an echo. The page warns you when that happens. Clicking the interviewer's window also counts as the candidate leaving theirs.

Each call takes about 2 GB of memory. While the computer is busy with other heavy work, live text and highlights come later, and the end of the transcript is written after the call. The interviewer's page says when that is still going on, so wait for it before you stop the app.

## Interview someone on another computer

The settings in `.env.example` only work on this computer. For a real candidate you need two more things:

1. A [LiveKit Cloud](https://cloud.livekit.io) project to carry the call. Put its URL, key and secret in `.env`, then restart. With Docker, that's `docker compose up` again.
2. A public `https` address that leads to port 3000, from a tunnel or a host. Browsers only allow the camera on `https`. Open the app through that address, so the candidate's link uses it too.

There is no login yet. Anyone who finds the address can create interviews, though they can't open yours. Don't leave it public.

## What the interviewer sees live

- **The transcript**, written while people are still talking. Listing technical words in the interview's topics makes them come out right more often.
- **Red and green words.** Everything the candidate says starts out light green. Words that sound read out turn light red, usually 10 to 20 seconds into an answer, with the reasons below them and a follow-up question to ask next. Green means no sign of reading, not proof: about 3 in 10 passages that people really read aloud stayed green, and so does any answer under 25 words.
- **The eye line**: green while the candidate looks at the screen, red when they look down, look away or leave the picture. A yellow background means their eyes moved as if following lines of text. If their camera stalls, the page starts it again.

The candidate sees none of this, and is told before joining that these checks run.

## What gets flagged

| Moment | What it takes |
| --- | --- |
| Another voice in the room | Words at the candidate's microphone that aren't in their voice and aren't the interviewer coming through their speakers. A short remark has to sound clearly different, or like a voice that was heard before. A clip is saved. |
| A different voice is answering | 20 seconds of answers in a new voice. A new microphone can also cause this. A clip is saved. |
| This answer sounds read out | At least 25 words in a row worded like writing, and another sign: a long pause first, eyes down or away while talking, eyes following lines of text, or leaving the window. |
| Sounds read out or rehearsed | Wording even more like writing, with no other sign. It can also be an answer the candidate prepared. |
| Left the interview window | Another window was in front for 2 seconds or more. Not counted while they share their screen. |

People who are talking use small everyday words all the time, such as "like", "just" or "that's". Written text has hardly any, and more long words. That difference is what "worded like writing" means here. The number of ums turned out to say almost nothing.

Grammar is deliberately not a sign. Good grammar would flag well-prepared people, and AI-text detectors [often misjudge](https://arxiv.org/abs/2304.02819) people who write English as a second language.

### How well it works

Measured with recordings of real people where possible, before any real interview.

| Transcript, on 360 clips from real video calls | Words wrong |
| --- | --- |
| Indian accents | 10.5% |
| American, British, Nigerian and Chinese accents | 14.5% |

| Reading | Result |
| --- | --- |
| 17 people reading statements aloud in video hearings | 70% of 105 passages marked |
| The same people answering questions | 11% of 119 passages marked, about half of them while looking down at notes |
| Engineers talking on podcasts, by wording alone | 1% marked |
| Answers written by ChatGPT, by wording alone | 86 to 99% marked |
| AI answers written to sound spoken | 33% marked by wording alone, all of them with one more sign |
| Eye line while looking at the screen | green 86 to 100% of the time |
| Eye line while reading from paper | red 60 to 86% of the time for most people |

| Room sound | Result |
| --- | --- |
| Quiet helper in a simulated room, five loudness levels | 179 of 200 remarks caught |
| Helper added to recordings of real video calls | 465 of 656 remarks caught, at least one in 80 of 82 calls |
| Second person in real meeting recordings | 102 of 159 remarks caught |
| Candidate alone, wrongly called another voice | 3 times in 116 minutes, 39 people |
| Interviewer's echo flagged by mistake | 0 of 60 |
| Coughs, doors, traffic and other noise flagged by mistake | 0 of 217 |
| New person takes over the microphone | 50 of 51 noticed, after 14 to 33 seconds |
| Same person moves to a much worse microphone | called a different voice in 14 of 25 |

After the last small change to the transcriber, only the simulated room, the noises and a third of the recordings of a candidate alone were measured again. The results stayed within 1%.

What it can't see: text read from right beside the camera, unless the wording gives it away. Help that makes no sound and causes no pause. A helper removed by noise-cancelling software on the candidate's computer. Any language other than English.

Not tried yet: a real candidate, a real helper in a real room, a call over the internet, Safari and Firefox.

## Let Claude judge the wording

By default, the transcript and all checks run on this computer and nothing is sent elsewhere. With `WORDING_CHECK=claude` in `.env`, answers that are already marked, or come close, are also sent to the Claude API. Claude says whether the wording sounds read, and writes a follow-up question about that exact answer. Candidates are told this before they join.

```
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

With Docker, set `ANTHROPIC_API_KEY` in `.env`. The containers can't see an `ant auth login`.

The model is `claude-opus-5-6`, which requires 30-day data retention. If it declines a request, the API falls back to another Claude model.

## Before real candidates

The candidate must agree on screen before joining, and the time is saved. The system still processes voice and face data, and some places have strict rules about that in hiring. Check yours, and decide how long to keep the saved interviews.

## How it's built

```
web/      Next.js app: setup, call, live record, review. Saves to SQLite.
agent/    The observer, in Python. Joins each call unseen and reports to the web app.
start.sh  Starts the LiveKit server, the web app and the observer.

Dockerfile    Builds the web app and the observer.
compose.yaml  Starts the same three with Docker.
```

| File | Job |
| --- | --- |
| `agent/voices.py` | Finds speech, tells voices apart, recognises echo |
| `agent/transcribe.py`, `agent/vocabulary.py` | Turn speech into text, expecting the candidate's name and technical words |
| `agent/room.py` | Decides whether another person spoke |
| `agent/eyes.py` | Works out where the candidate looks and counts lines read |
| `agent/answers.py` | Groups questions and answers, weighs the signs |
| `agent/wording.py` | The optional Claude check |

Tests:

```
cd agent && uv run pytest
cd web && npm test      # rebuilds the app, so stop start.sh first
```

## Credits

Speech is transcribed by [Parakeet Ultra](https://huggingface.co/moondream/parakeet-ultra) from Moondream, built on [NVIDIA's Parakeet v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) and packaged by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The other models are Silero VAD, WeSpeaker's CAM++ and Google's MediaPipe Face Landmarker.
