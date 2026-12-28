"use client";

import { LiveKitRoom, RoomAudioRenderer, useLocalParticipant } from "@livekit/components-react";
import { AudioPresets, type RoomOptions } from "livekit-client";
import Link from "next/link";
import { useEffect, useState } from "react";
import type { InterviewInfo, RecordEvent } from "@/lib/types";
import { EyeLine } from "./eye-line";
import { useLiveRecord } from "./live";
import { AskNext, CheckList, clock, FlagEntry, isFlag, placeMs, Transcript, useFeed } from "./record";
import { post } from "./post";
import { closedBecause, Stage } from "./stage";

/** Links made before there were codes have a key that is too long to read out. */
const SHORT_CODE = /^[a-z]{3}-[a-z]{4}-[a-z]{3}$/;

function CandidateLink({ joinKey }: { joinKey: string }) {
  const [copied, setCopied] = useState(false);
  const [origin, setOrigin] = useState("");
  useEffect(() => setOrigin(window.location.origin), []);
  const link = `${origin}/join/${joinKey}`;
  return (
    <div>
      <div className="link">
        <input readOnly value={link} aria-label="Candidate link" onFocus={(e) => e.target.select()} />
        <button
          type="button"
          onClick={async () => {
            await navigator.clipboard.writeText(link);
            setCopied(true);
            setTimeout(() => setCopied(false), 1800);
          }}
        >
          {copied ? "Copied" : "Copy link"}
        </button>
      </div>
      {SHORT_CODE.test(joinKey) && (
        <p className="code">
          Or tell them this code. They choose Candidate on the first page and type it in: <strong>{joinKey}</strong>
        </p>
      )}
    </div>
  );
}

function Elapsed({ since }: { since: number }) {
  const [now, setNow] = useState(since);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [since]);
  return <span className="elapsed">{clock(now - since)}</span>;
}

function transcriptText(interview: InterviewInfo, events: RecordEvent[]) {
  const start = interview.startedAt ?? events[0]?.startMs ?? 0;
  const lines = events.map((event) => {
    const at = clock(placeMs(event) - start);
    if (isFlag(event)) {
      const quote = event.quote ? ` "${event.quote}"` : "";
      return `[${at}] ** ${event.title}.${quote} ${event.reasons.join(" ")}`;
    }
    return `[${at}] ${event.speaker === "candidate" ? interview.candidate : "Interviewer"}: ${event.text}`;
  });
  return `${interview.role}: ${interview.candidate}\n\n${lines.join("\n")}\n`;
}

function Review({
  interview,
  events,
  hostKey,
  observing,
}: {
  interview: InterviewInfo;
  events: RecordEvent[];
  hostKey: string;
  observing: boolean;
}) {
  const flags = events.filter(isFlag);
  const start = interview.startedAt ?? events[0]?.startMs ?? 0;
  const writing = observing && interview.checks.stillWriting;

  function download() {
    const url = URL.createObjectURL(new Blob([transcriptText(interview, events)], { type: "text/plain" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${interview.candidate} - ${interview.role}.txt`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <main className="review">
      <header>
        <Link href="/" className="back">
          All interviews
        </Link>
        <h1>{interview.candidate}</h1>
        <p>
          {interview.role}
          {interview.startedAt && interview.endedAt && (
            <>, {clock(interview.endedAt - interview.startedAt)} long</>
          )}
        </p>
      </header>
      <section className="moments">
        <h2>
          {flags.length > 0
            ? `Moments to check (${flags.length})`
            : writing
              ? "No moments flagged so far"
              : "No moments were flagged"}
        </h2>
        {flags.length > 0 && (
          <p className="hint">
            These are prompts to look closer, not proof. Play the clip and read the answer before you decide.
          </p>
        )}
        <CheckList interview={interview} observing={observing} />
        {flags.map((flag) => (
          <article key={flag.id} className="entry">
            <time>{clock(placeMs(flag) - start)}</time>
            <FlagEntry flag={flag} hostKey={hostKey} quoted />
          </article>
        ))}
      </section>
      <section className="full">
        <div className="full-head">
          <h2>Transcript</h2>
          <button type="button" className="quiet" onClick={download} disabled={events.length === 0}>
            Download
          </button>
        </div>
        {writing ? (
          <p className="hint" role="status">
            The end of the interview is still being written down. It appears here by itself.
          </p>
        ) : (
          events.length === 0 && <p className="hint">Nothing was said while the call was being transcribed.</p>
        )}
        <Transcript events={events} interview={interview} hostKey={hostKey} follow={false} />
      </section>
    </main>
  );
}

/** Shown when both people are in one room, or somebody tries out both sides on one computer. */
function SameVoice() {
  const { localParticipant, isMicrophoneEnabled } = useLocalParticipant();
  if (!isMicrophoneEnabled) return null;
  return (
    <div className="fix" role="alert">
      <p>Both microphones hear the same voice, so what the candidate says isn&rsquo;t being written down.</p>
      <button type="button" className="quiet" onClick={() => void localParticipant.setMicrophoneEnabled(false)}>
        Mute my microphone
      </button>
    </div>
  );
}

/** What was said, with live text and the checks, beside the call. */
function RecordPanel({
  interview,
  saved,
  hostKey,
  observing,
  problem,
}: {
  interview: InterviewInfo;
  saved: RecordEvent[];
  hostKey: string;
  observing: boolean;
  problem: string;
}) {
  const events = useLiveRecord(saved);
  return (
    <aside className="panel" aria-label="Interview record">
      <header>
        <div>
          <h1>{interview.role}</h1>
          {interview.topics && <p className="topics">{interview.topics}</p>}
        </div>
        {interview.startedAt && <Elapsed since={interview.startedAt} />}
      </header>
      <CheckList interview={interview} observing={observing} />
      {observing && interview.checks.sameVoice && <SameVoice />}
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      {events.length === 0 ? (
        <p className="empty">
          {observing
            ? "The transcript appears here once someone speaks."
            : "The transcript and checks aren\u2019t connected yet. Until they are, nothing is being written down."}
        </p>
      ) : (
        <Transcript events={events} interview={interview} hostKey={hostKey} follow />
      )}
      <AskNext events={events} />
    </aside>
  );
}

/** The interviewer's own voice, sent clearly enough to be written down well. */
const CALL_OPTIONS: RoomOptions = {
  audioCaptureDefaults: { echoCancellation: true, autoGainControl: true, noiseSuppression: true, voiceIsolation: false },
  publishDefaults: { dtx: false, audioPreset: AudioPresets.musicHighQuality },
};

type Call = { url: string; token: string };

export function HostRoom({ hostKey }: { hostKey: string }) {
  const { interview, observing, events, missing } = useFeed(hostKey);
  const [call, setCall] = useState<Call | null>(null);
  const [problem, setProblem] = useState("");
  const [ending, setEnding] = useState(false);

  // If the observer never arrived, or stopped during the call, ask for another one.
  useEffect(() => {
    if (!call || observing) return;
    const timer = setInterval(() => void post(`/api/host/${hostKey}/observer`), 5000);
    return () => clearInterval(timer);
  }, [call, observing, hostKey]);

  async function join() {
    setProblem("");
    const answer = await post<Call>(`/api/host/${hostKey}/token`);
    if ("error" in answer) setProblem(answer.error);
    else setCall(answer);
  }

  async function end() {
    setEnding(true);
    const answer = await post(`/api/host/${hostKey}/end`);
    if ("error" in answer) {
      setEnding(false);
      setProblem(answer.error);
    }
  }

  if (missing) {
    return (
      <main className="message">
        <h1>Interview not found</h1>
        <p>Check the link, or go back to your interviews.</p>
        <Link href="/">All interviews</Link>
      </main>
    );
  }
  if (!interview) return <main className="message" aria-busy="true" />;
  if (interview.endedAt) {
    return <Review interview={interview} events={events} hostKey={hostKey} observing={observing} />;
  }
  if (!call && ending) return <main className="message" aria-busy="true" />;

  if (!call) {
    return (
      <main className="lobby">
        <Link href="/" className="back">
          All interviews
        </Link>
        <h1>{interview.candidate}</h1>
        <p className="sub">{interview.role}</p>
        <h2>Send this link to {interview.candidate}</h2>
        <CandidateLink joinKey={interview.joinKey} />
        <button type="button" className="primary" onClick={join}>
          Join the call
        </button>
        {problem && (
          <p className="error" role="alert">
            {problem}
          </p>
        )}
      </main>
    );
  }

  return (
    <LiveKitRoom
      className="room"
      serverUrl={call.url}
      token={call.token}
      connect
      audio
      video
      options={CALL_OPTIONS}
      onDisconnected={(reason) => {
        setCall(null);
        setProblem(closedBecause(reason));
      }}
      onMediaDeviceFailure={() =>
        setProblem("Your camera or microphone is blocked. Allow both in the browser's address bar, then reload.")
      }
    >
      <RoomAudioRenderer />
      <Stage
        them="candidate"
        themName={interview.candidate}
        waiting={
          <>
            <p>{interview.candidate} hasn&rsquo;t joined yet. Send them this link:</p>
            <CandidateLink joinKey={interview.joinKey} />
          </>
        }
        underVideo={<EyeLine />}
      >
        <button type="button" className="control leave" onClick={end} disabled={ending}>
          <span>{ending ? "Ending\u2026" : "End interview"}</span>
        </button>
      </Stage>
      <RecordPanel interview={interview} saved={events} hostKey={hostKey} observing={observing} problem={problem} />
    </LiveKitRoom>
  );
}
