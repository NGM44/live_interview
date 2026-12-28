"""The observer. It joins each interview unseen, writes the transcript and looks for outside help.

It only reports what it noticed and why. It never scores or judges the candidate.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
from collections import deque
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import sherpa_onnx
from livekit import rtc
from livekit.agents import AgentServer, JobContext, JobProcess, JobRequest, WorkerPermissions, cli
from livekit.rtc.participant import PublishDataError

from answers import FOLLOW_UPS, SUPPORTED, Answer, Conversation, Line, Reading, signs, sounds_read, written_like
from eyes import EyeTracker, Gaze, Seen, lines_followed
from report import Report
from room import OtherVoice, RoomCheck
from transcribe import Transcriber, telling_words, words
from vocabulary import expected_words
from voices import RATE, Speech, Splitter, VoiceMatcher, find_echo, join
from wording import Verdict, WordingCheck

log = logging.getLogger("observer")
# The video decoder warns about every dropped frame, which would bury everything else in the log.
logging.getLogger("livekit").setLevel(logging.ERROR)
MODELS = Path(__file__).parent / "models"
VAD = str(MODELS / "silero_vad.onnx")


def now_ms() -> int:
    return int(time.time() * 1000)


def as_event(line: Line, read: list[tuple[int, int]] | None = None) -> dict:
    """`read` marks the words that sound read out."""
    times = {"startMs": line.start_ms, "endMs": line.end_ms}
    return {"id": line.id, "type": "speech", "speaker": line.speaker, "text": line.text, "read": read or []} | times


@dataclass
class Growing:
    """The latest line of the transcript. It grows while its speaker carries on after a short pause."""

    id: str
    speaker: str
    pieces: list[Speech]


class Observer:
    # Words come out better when the transcriber hears whole sentences instead of scraps.
    SHORT_PAUSE_MS = 1500
    LONGEST_LINE_MS = 15_000
    LONGEST_FINISH = 15 * 60

    def __init__(self, room: rtc.Room, job: dict, transcriber: Transcriber, matcher: VoiceMatcher):
        self.room = room
        self.role = ""
        self.report = Report(job["interviewId"])
        # A rejoined call gets a new observer, so ids must not clash with the last one's.
        self.session = secrets.token_hex(3)
        self.count = 0

        self.transcriber = transcriber
        self.matcher = matcher
        self.room_check = RoomCheck(matcher, transcriber)
        self.speech = {"interviewer": Splitter(VAD), "candidate": Splitter(VAD)}
        self.faint = Splitter(VAD, sensitive=True)
        self.eyes = EyeTracker(str(MODELS / "face_landmarker.task"))
        self.gaze = Gaze()

        self.conversation = Conversation()
        self.latest: Growing | None = None
        self.next_ids: dict[str, str] = {}
        self.saved: dict[str, dict] = {}
        self.shown: dict[str, dict] = {}
        self.had_video: list[bool] = []
        self.same_voice: deque[int] = deque(maxlen=2)
        self.wording: WordingCheck | None = None
        self.verdicts: dict[str, tuple[int, Verdict | None]] = {}
        self.read_flags: dict[str, dict] = {}
        self.voice_flags: list[dict] = []
        self.repeated: set[str] = set()
        self.away: dict[str, dict] = {}

        # Speech is handled one piece at a time, so the transcript stays in order.
        self.heard: asyncio.Queue[Callable[[], Awaitable[None]]] = asyncio.Queue()
        self.ears = ThreadPoolExecutor(1)
        self.sight = ThreadPoolExecutor(1)
        self.tasks: set[asyncio.Task] = set()
        self.last_work: set[asyncio.Task] = set()
        self.ended = False

    # Connecting

    def start(self) -> None:
        self.room.on("track_subscribed", self.on_track)
        self.room.on("data_received", self.on_data)
        self.room.on("participant_connected", lambda _: self.note_start())
        self.background(self.learn_words())
        self.background(self.handle_speech())
        self.background(self.write_live())
        self.background(self.report_checks())
        if os.environ.get("WORDING_CHECK") == "claude":
            self.background(self.connect_claude())

    def background(self, work: Awaitable[None], must_finish: bool = False) -> None:
        """Runs work alongside the call. Work that must finish gets a few seconds after the call ends."""
        task = asyncio.ensure_future(work)
        group = self.last_work if must_finish else self.tasks
        group.add(task)

        def done(task: asyncio.Task) -> None:
            group.discard(task)
            if not task.cancelled() and task.exception():
                log.error("Something in the observer failed", exc_info=task.exception())

        task.add_done_callback(done)

    def note_start(self) -> None:
        if {"interviewer", "candidate"} <= {p.identity for p in self.room.remote_participants.values()}:
            self.report.started()

    async def learn_words(self) -> None:
        interview = await self.report.interview()
        self.role = interview["role"]
        self.transcriber.expect(expected_words(interview["role"], interview["topics"]), interview["candidate"].split())

    def tell(self, topic: str, message: dict, reliable: bool = True) -> None:
        """Shows the interviewer something at once. The candidate's browser is never sent any of it."""
        if "interviewer" in {person.identity for person in self.room.remote_participants.values()}:
            self.background(self.send(json.dumps(message, separators=(",", ":")), topic, reliable))

    async def send(self, message: str, topic: str, reliable: bool) -> None:
        try:
            await self.room.local_participant.publish_data(
                message, reliable=reliable, destination_identities=["interviewer"], topic=topic
            )
        except PublishDataError:
            pass  # The call just closed. Everything that matters is saved separately.

    async def connect_claude(self) -> None:
        check = WordingCheck()
        if await check.works():
            self.wording = check

    def on_track(
        self, track: rtc.Track, publication: rtc.RemoteTrackPublication, person: rtc.RemoteParticipant
    ) -> None:
        if publication.source == rtc.TrackSource.SOURCE_MICROPHONE and person.identity in self.speech:
            self.background(self.listen(track, person.identity))
        elif publication.source == rtc.TrackSource.SOURCE_CAMERA and person.identity == "candidate":
            self.background(self.watch(track))

    # Listening

    async def listen(self, track: rtc.Track, speaker: str) -> None:
        stream = rtc.AudioStream(track, sample_rate=RATE, num_channels=1, frame_size_ms=100)
        async for event in stream:
            samples = np.frombuffer(event.frame.data, np.int16).astype(np.float32) / 32768
            now = now_ms()
            self.queue_speech(speaker, self.speech[speaker].feed(samples, now))
            if speaker == "candidate":
                self.queue_faint(self.faint.feed(samples, now))

    def queue_speech(self, speaker: str, found: list[Speech]) -> None:
        for speech in found:
            interviewer = self.interviewer_around(speech) if speaker == "candidate" else None
            self.heard.put_nowait(lambda s=speech, i=interviewer: self.on_speech(speaker, s, i))

    def queue_faint(self, found: list[Speech]) -> None:
        for speech in found:
            interviewer = self.interviewer_around(speech)
            self.heard.put_nowait(lambda s=speech, i=interviewer: self.on_faint(s, i))

    def interviewer_around(self, speech: Speech) -> Speech:
        return self.speech["interviewer"].recent(speech.start_ms - 3000, speech.end_ms + 500)

    async def handle_speech(self) -> None:
        while True:
            handle = await self.heard.get()
            try:
                await handle()
            except Exception:
                log.exception("A piece of speech could not be handled")
            finally:
                self.heard.task_done()

    async def on_speech(self, speaker: str, speech: Speech, interviewer: Speech | None) -> None:
        """Writes down speech once there is a pause."""
        line_id = self.line_id(speaker, speech)
        if speaker == "candidate":
            theirs = await self.think(self.is_candidate, speech, interviewer)
            self.check_takeover()
            if not theirs:
                self.take_back(line_id, speaker, speech)
                return
        pieces = self.with_earlier(speaker, speech)
        line = await self.write(line_id, speaker, pieces)
        if not line.text:
            self.take_back(line_id, speaker, speech)
            return
        self.next_ids.pop(speaker, None)
        self.latest = Growing(line_id, speaker, pieces)
        self.conversation.put(line)
        if speaker == "interviewer":
            self.save(line)
            return
        *earlier, answer = self.conversation.answers()
        self.note_repeats(line, answer)
        self.check_answer(answer, earlier)

    async def write_live(self) -> None:
        """Keeps showing the interviewer what is being said, before the speaker pauses."""
        while True:
            started = time.monotonic()
            for speaker, splitter in self.speech.items():
                speech = splitter.unfinished()
                # Finished speech goes first, so live text never holds up the transcript.
                if speech and len(speech.samples) > RATE // 2 and self.heard.empty():
                    interviewer = self.interviewer_around(speech) if speaker == "candidate" else None
                    self.heard.put_nowait(lambda w=speaker, s=speech, i=interviewer: self.on_unfinished(w, s, i))
                    await self.heard.join()
            # Long sentences take longer to write down, so rest at least as long as the work took.
            await asyncio.sleep(max(0.4, time.monotonic() - started))

    async def on_unfinished(self, speaker: str, speech: Speech, interviewer: Speech | None) -> None:
        if speaker == "candidate" and not await self.think(self.may_be_candidate, speech, interviewer):
            return
        line = await self.write(self.line_id(speaker, speech), speaker, self.with_earlier(speaker, speech))
        if not line.text:
            return
        if speaker == "interviewer":
            self.show(as_event(line))
            return
        *earlier, answer = self.conversation.answers(line)
        reading = self.judge(answer, earlier)
        marks = reading.marks() if reading else {}
        for number, said in enumerate(answer.lines):
            self.show(as_event(said, marks.get(number)))

    async def write(self, line_id: str, speaker: str, pieces: list[Speech]) -> Line:
        speech = join(pieces)
        heard = await self.think(self.transcriber.hear, speech.samples)
        times = [(place, speech.start_ms + ms) for place, ms in heard.times]
        return Line(line_id, speaker, speech.start_ms, speech.end_ms, heard.text, times)

    async def think(self, work: Callable, *about):
        """Runs heavy work beside the call, one job at a time."""
        return await asyncio.get_running_loop().run_in_executor(self.ears, work, *about)

    def with_earlier(self, speaker: str, speech: Speech) -> list[Speech]:
        """This piece, together with the ones before it if they belong to the same sentence."""
        latest = self.latest
        if not latest or latest.speaker != speaker or speech.start_ms - latest.pieces[-1].end_ms > self.SHORT_PAUSE_MS:
            return [speech]
        if speech.end_ms - latest.pieces[0].start_ms > self.LONGEST_LINE_MS:
            return [speech]
        return [*latest.pieces, speech]

    def line_id(self, speaker: str, speech: Speech) -> str:
        """Live text has the same id as the finished line that takes its place."""
        if len(self.with_earlier(speaker, speech)) > 1:
            return self.latest.id
        if speaker not in self.next_ids:
            self.next_ids[speaker] = self.new_id("line")
        return self.next_ids[speaker]

    def save(self, line: Line, read: list[tuple[int, int]] | None = None) -> None:
        """Shows a finished line at once and adds it to the record, unless nothing about it changed."""
        event = as_event(line, read)
        self.show(event)
        if event != self.saved.get(line.id):
            self.saved[line.id] = event
            self.report.event(event)

    def show(self, event: dict) -> None:
        if event != self.shown.get(event["id"]):
            self.shown[event["id"]] = event
            self.tell("speech", event)

    def take_back(self, line_id: str, speaker: str, speech: Speech) -> None:
        """Removes live text that turned out to be somebody else's words, or only noise."""
        self.show(as_event(Line(line_id, speaker, speech.start_ms, speech.end_ms, "", [])))

    def is_candidate(self, speech: Speech, interviewer: Speech) -> bool:
        """Whether this was the candidate, and not the interviewer's voice or somebody else's."""
        echo = find_echo(speech, interviewer)
        if echo.strength > RoomCheck.ECHO_ABOVE:
            # The candidate's speakers would play it later than this, so one voice reached both microphones.
            if abs(echo.delay_ms) <= 60:
                self.same_voice.append(speech.end_ms)
            return False
        if not self.matcher.ready:
            self.matcher.learn(speech)
            return True
        return self.matcher.is_candidate(speech)

    def may_be_candidate(self, speech: Speech, interviewer: Speech) -> bool:
        """A quicker look at speech that isn't finished, which leaves the voice profile alone."""
        if find_echo(speech, interviewer).strength > RoomCheck.ECHO_ABOVE:
            return False
        latest = speech.part(max(0, len(speech.samples) - 3 * RATE), len(speech.samples))
        return self.matcher.may_be_candidate(latest)

    # Someone else in the room

    def check_takeover(self) -> None:
        first = self.matcher.takeover()
        if not first:
            return
        flag = {"id": self.new_id("takeover"), "type": "flag", "kind": "voice_changed"}
        flag |= {"startMs": first.start_ms, "endMs": first.end_ms, "title": "A different voice is answering"}
        flag["reasons"] = [
            f"For {VoiceMatcher.TAKEOVER_SECONDS} seconds, the voice at the microphone didn't sound like the candidate "
            "did earlier.",
            "A new microphone or headset can cause this. So can a different person.",
        ]
        self.report.event(flag)
        self.background(self.save_clip(flag, flag["endMs"], first), must_finish=True)

    async def on_faint(self, speech: Speech, interviewer: Speech) -> None:
        for voice in await self.think(self.room_check.hear, speech, interviewer):
            self.flag_voice(voice)

    def flag_voice(self, voice: OtherVoice) -> None:
        flag = self.voice_flags[-1] if self.voice_flags else None
        carries_on = flag and flag["startMs"] <= voice.start_ms < flag["endMs"] + 4000
        if carries_on and voice.end_ms - flag["startMs"] < 30_000:
            flag["endMs"] = max(flag["endMs"], voice.end_ms)
            flag["quote"] += " " + voice.text
        else:
            flag = {"id": self.new_id("voice"), "type": "flag", "kind": "second_voice"}
            flag |= {"startMs": voice.start_ms, "endMs": voice.end_ms, "title": "Another voice in the room"}
            flag |= {"quote": voice.text, "reasons": ["This voice doesn't match the candidate's."]}
            if voice.quiet:
                flag["reasons"].append("It was much quieter, so probably further from the microphone.")
            self.voice_flags.append(flag)
        heard_again = "The same voice was heard more than once."
        if voice.repeated and heard_again not in flag["reasons"]:
            flag["reasons"].append(heard_again)
        self.report.event(flag)
        self.background(self.save_clip(flag, flag["endMs"], voice.around), must_finish=True)
        # The candidate may have used these words already, if the voice only became certain now.
        for answer in self.conversation.answers():
            for line in answer.lines:
                self.note_repeats(line, answer)

    async def save_clip(self, flag: dict, end_ms: int, around: Speech) -> None:
        """Keeps the sound from two seconds before the voice to two seconds after it."""
        await asyncio.sleep(max(0, end_ms + 2200 - now_ms()) / 1000)
        if flag["endMs"] != end_ms:
            return  # The voice carried on, and a later call saves the longer clip.
        sound = self.speech["candidate"].recent(flag["startMs"] - 2000, end_ms + 2000)
        if sound.start_ms > flag["startMs"]:
            sound = around  # That was too long ago, so use what was kept with the voice.
        name = f"{self.new_id('clip')}.wav"
        self.report.clip(name, sound.samples)
        flag["clip"] = name
        self.report.event(flag)

    def note_repeats(self, line: Line, answer: Answer) -> None:
        """Adds to the flag when the candidate goes on to use the other voice's words."""
        for flag in self.voice_flags:
            if flag["id"] in self.repeated or not 0 <= line.end_ms - flag["endMs"] <= 20_000:
                continue
            later = line.after(flag["endMs"])
            shared = telling_words(later) & telling_words(flag["quote"]) - telling_words(answer.question)
            if len(shared) >= 2:
                self.repeated.add(flag["id"])
                same = ", ".join(sorted(shared, key=later.lower().find)[:5])
                flag["reasons"].append(f"The candidate then used the same words: {same}.")
                self.report.event(flag)

    # Answers that sound read out

    def judge(self, answer: Answer, earlier: list[Answer]) -> Reading | None:
        away = [(flag["startMs"], flag["endMs"]) for flag in self.away.values()]
        since = answer.asked_ms if answer.asked_ms is not None else answer.start_ms
        seen = [look for look in self.gaze.seen if since <= look.at_ms <= answer.end_ms]
        _, verdict = self.verdicts.get(answer.id, (0, None))
        reason = verdict.reason if verdict and verdict.sounds_read else None
        return sounds_read(answer, signs(answer, earlier, seen, away), reason)

    def check_answer(self, answer: Answer, earlier: list[Answer]) -> None:
        reading = self.judge(answer, earlier)
        marks = reading.marks() if reading else {}
        for number, line in enumerate(answer.lines):
            self.save(line, marks.get(number))
        if reading:
            self.flag_answer(answer, reading)
        # Claude is only asked about answers that something else already points to.
        said, (checked, verdict) = len(words(answer.text)), self.verdicts.get(answer.id, (0, None))
        if self.wording and said >= 30 and said - checked >= 40 and (reading or written_like(answer) >= SUPPORTED):
            self.verdicts[answer.id] = (said, verdict)
            self.background(self.ask_claude(answer, said), must_finish=True)

    async def ask_claude(self, answer: Answer, said: int) -> None:
        verdict = await self.wording.check(self.role, answer.question, answer.text)
        if verdict:
            self.verdicts[answer.id] = (said, verdict)
            answers = self.conversation.answers()
            number = [other.id for other in answers].index(answer.id)
            self.check_answer(answers[number], answers[:number])

    def flag_answer(self, answer: Answer, reading: Reading) -> None:
        flag = self.read_flags.get(answer.id)
        if not flag:
            follow_up = FOLLOW_UPS[len(self.read_flags) % len(FOLLOW_UPS)]
            flag = {"id": self.new_id("read"), "type": "flag", "kind": "read_out", "followUp": follow_up}
            self.read_flags[answer.id] = flag
        _, verdict = self.verdicts.get(answer.id, (0, None))
        if verdict:
            flag["followUp"] = verdict.follow_up
        flag |= {"title": reading.title, "startMs": answer.start_ms, "endMs": answer.end_ms}
        flag |= {"quote": reading.quote(answer), "reasons": reading.reasons}
        self.report.event(flag)

    # Watching

    async def watch(self, track: rtc.Track) -> None:
        stream = rtc.VideoStream(track, capacity=1, format=rtc.VideoBufferType.RGB24)
        loop, last, counted, lines = asyncio.get_running_loop(), 0, 0, 0
        async for event in stream:
            now = now_ms()
            if now - last < 60:  # Fifteen looks a second are enough to see a line of text being read.
                continue
            last, frame = now, event.frame
            picture = np.frombuffer(frame.data, np.uint8).reshape(frame.height, frame.width, 3)
            seen = self.gaze.add(await loop.run_in_executor(self.sight, self.eyes.see, picture, now), now)
            if now - counted > 1000:
                counted, lines = now, lines_followed(self.gaze.since(now - 25_000))
            look = {"at": now, "x": round(seen.side, 1), "look": seen.where, "lines": lines}
            self.tell("eyes", look, reliable=False)

    def on_data(self, packet: rtc.DataPacket) -> None:
        if packet.topic != "client" or not packet.participant or packet.participant.identity != "candidate":
            return
        try:
            message = json.loads(packet.data)
            key, ms, back = str(message["id"]), int(message["ms"]), bool(message["back"])
        except (ValueError, KeyError, TypeError):
            return
        now, ms = now_ms(), min(max(ms, 0), 3_600_000)
        flag = self.away.get(key)
        if not flag:
            flag = {"id": self.new_id("away"), "type": "flag", "kind": "left_window"}
            flag |= {"title": "Left the interview window", "startMs": now - ms}
            self.away[key] = flag
        length = f"{ms / 1000:.0f} seconds" if ms < 90_000 else f"{ms / 60_000:.0f} minutes"
        so_far = "" if back else " so far"
        flag |= {"endMs": now, "reasons": [f"Another window or app was in front for {length}{so_far}."]}
        self.report.event(flag)

    # Showing which checks are working

    async def report_checks(self) -> None:
        while True:
            if self.candidate():
                self.had_video.append(bool(self.gaze.since(now_ms() - 3000)))
            self.report.checks(self.final_checks(still_writing=True) if self.ended else self.checks())
            await asyncio.sleep(5)

    def candidate(self) -> rtc.RemoteParticipant | None:
        return next((p for p in self.room.remote_participants.values() if p.identity == "candidate"), None)

    def checks(self) -> dict:
        person = self.candidate()
        live = {pub.source for pub in person.track_publications.values() if not pub.muted} if person else set()

        def state(on: bool, note: str) -> dict:
            return {"state": "on" if on else "waiting", "note": note}

        if not person:
            voices = eyes = state(False, "Waiting for them")
        else:
            if rtc.TrackSource.SOURCE_MICROPHONE not in live:
                voices = state(False, "Microphone off")
            elif not self.matcher.ready:
                voices = state(False, f"Learning voice, {self.matcher.progress:.0%}")
            elif person.attributes.get("micFiltered") == "yes":
                voices = state(False, "Weak, mic is filtered")
            else:
                voices = state(True, "Listening")
            if rtc.TrackSource.SOURCE_CAMERA not in live:
                eyes = state(False, "Camera off")
            else:
                looks = self.gaze.since(now_ms() - 3000)
                seen = any(look.where != "hidden" for look in looks)
                eyes = state(seen, "Watching" if seen else "No face in view" if looks else "Waiting for video")
        wording = state(True, "With Claude" if self.wording else "Basic rules")
        # Both people are in one room, or somebody is trying out both sides alone.
        same_voice = len(self.same_voice) == 2 and now_ms() - self.same_voice[0] < 60_000
        return {"voices": voices, "eyes": eyes, "wording": wording, "sameVoice": same_voice}

    def final_checks(self, still_writing: bool = False) -> dict:
        """How far each check can be trusted for the whole interview."""
        looks, heard = self.gaze.counts, self.matcher.ready
        seen = looks.total() - looks["hidden"]
        eyes = f"On the screen {looks['screen'] / seen:.0%}" if seen else "Never saw their face"
        without_video = self.had_video.count(False) / max(len(self.had_video), 1)
        if seen and without_video >= 0.1:
            eyes += f", no video {without_video:.0%} of the time"
        return {
            "voices": {"state": "on" if heard else "off", "note": "Ran" if heard else "Too little speech"},
            "eyes": {"state": "on" if seen > looks.total() / 2 and without_video < 0.5 else "off", "note": eyes},
            "wording": {"state": "on", "note": "Ran with Claude" if self.wording else "Ran, basic rules"},
            "stillWriting": still_writing,
        }

    # Finishing

    async def finish(self) -> None:
        """Writes down what is still waiting. That takes a second, or minutes if the computer couldn't keep up."""
        self.ended = True
        self.report.checks(self.final_checks(still_writing=True))
        for speaker, splitter in self.speech.items():
            self.queue_speech(speaker, splitter.flush())
        self.queue_faint(self.faint.flush())
        try:
            await asyncio.wait_for(self.heard.join(), timeout=self.LONGEST_FINISH)
        except TimeoutError:
            log.error("The end of the interview was not transcribed in time.")
        if self.last_work:
            await asyncio.wait(self.last_work, timeout=8)
        for task in list(self.tasks):
            task.cancel()
        self.report.checks(self.final_checks())
        await self.report.close()

    def new_id(self, kind: str) -> str:
        self.count += 1
        return f"{kind}-{self.session}-{self.count}"


def get_ready(process: JobProcess) -> None:
    voices = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(MODELS / "voice_match.onnx"))
    process.userdata["voices"] = sherpa_onnx.SpeakerEmbeddingExtractor(voices)


server = AgentServer(
    setup_fnc=get_ready,
    initialize_process_timeout=60,
    drain_timeout=1,
    # Ending the call starts this clock too, so it has to leave time for writing down the last words.
    shutdown_process_timeout=Observer.LONGEST_FINISH + 60,
    num_idle_processes=1,
    job_memory_warn_mb=4000,
    # A fully busy computer would be refused, and the call would go on without its only observer.
    load_fnc=lambda: 0.0,
    port=0,
    permissions=WorkerPermissions(can_publish=False, can_publish_data=True, hidden=True),
)


async def accept(request: JobRequest) -> None:
    await request.accept(name="Observer", identity="observer")


@server.rtc_session(agent_name="interview-observer", on_request=accept)
async def observe(ctx: JobContext) -> None:
    transcriber, matcher = Transcriber(MODELS / "speech"), VoiceMatcher(ctx.proc.userdata["voices"])
    observer = Observer(ctx.room, json.loads(ctx.job.metadata), transcriber, matcher)
    ctx.add_shutdown_callback(observer.finish)
    observer.start()
    await ctx.connect()
    observer.note_start()
    # This is too large to keep in memory between calls. What is said while it loads waits its turn.
    await observer.think(transcriber.load)


if __name__ == "__main__":
    cli.run_app(server)
