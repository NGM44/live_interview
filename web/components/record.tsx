"use client";

import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import type { CheckState, Feed, FlagEvent, InterviewInfo, RecordEvent, SpeechEvent } from "@/lib/types";
import { PlayIcon, StopIcon } from "./icons";

export function clock(ms: number) {
  const total = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

export const isFlag = (event: RecordEvent): event is FlagEvent => event.type === "flag";

/** Where an event belongs in the transcript. A remark about a whole answer goes after it. */
export const placeMs = (event: RecordEvent) =>
  isFlag(event) && event.kind === "read_out" ? event.endMs : event.startMs;

export const byPlace = (a: RecordEvent, b: RecordEvent) => placeMs(a) - placeMs(b);

/** Polls the server, so a reload or a dropped connection never loses the record. */
export function useFeed(hostKey: string) {
  const [interview, setInterview] = useState<InterviewInfo | null>(null);
  const [events, setEvents] = useState<Map<string, RecordEvent>>(new Map());
  const [observing, setObserving] = useState(false);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    let stopped = false;
    let rev = 0;
    let heardAt = Date.now();
    let timer: ReturnType<typeof setTimeout>;

    async function poll() {
      try {
        const response = await fetch(`/api/host/${hostKey}/feed?after=${rev}`, {
          signal: AbortSignal.timeout(8000),
        });
        if (stopped) return;
        if (response.status === 404) return setMissing(true);
        if (response.ok) {
          const feed = (await response.json()) as Feed;
          rev = feed.rev;
          heardAt = Date.now();
          setInterview(feed.interview);
          setObserving(feed.observing);
          if (feed.events.length > 0) {
            setEvents((known) => new Map([...known, ...feed.events.map((e) => [e.id, e] as const)]));
          }
          // The observer finishes writing after the call closes.
          const ended = feed.interview.endedAt;
          if (ended && !feed.observing && Date.now() - ended > 60_000) return;
        }
      } catch {
        // Network blip: the next poll catches up from the same revision.
      }
      // Old results must not look like live ones.
      if (Date.now() - heardAt > 8000) setObserving(false);
      if (!stopped) timer = setTimeout(poll, 1200);
    }

    poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [hostKey]);

  const ordered = useMemo(() => [...events.values()].sort(byPlace), [events]);
  return { interview, observing, events: ordered, missing };
}

function ClipButton({ hostKey, name }: { hostKey: string; name: string }) {
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState(false);
  return (
    <>
      <button
        type="button"
        className="clip"
        onClick={() => {
          const player = audio.current;
          if (!player) return;
          if (playing) player.pause();
          else {
            player.currentTime = 0;
            void player.play();
          }
        }}
      >
        {playing ? <StopIcon /> : <PlayIcon />}
        {playing ? "Stop" : "Play clip"}
      </button>
      <audio
        ref={audio}
        preload="none"
        src={`/api/host/${hostKey}/clips/${name}`}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
      />
    </>
  );
}

export function FlagEntry({ flag, hostKey, quoted }: { flag: FlagEvent; hostKey: string; quoted: boolean }) {
  return (
    <div className="flag" data-kind={flag.kind}>
      <p className="flag-title">{flag.title}</p>
      {quoted && flag.quote && (
        <p>
          <mark>{flag.quote}</mark>
        </p>
      )}
      <ul>
        {flag.reasons.map((reason) => (
          <li key={reason}>{reason}</li>
        ))}
      </ul>
      {flag.clip && <ClipButton hostKey={hostKey} name={flag.clip} />}
    </div>
  );
}

/** Groups the words of a line by whether they sound read out. */
function runs(text: string, read: [from: number, to: number][]) {
  const found: { read: boolean; words: string[] }[] = [];
  for (const { 0: word, index } of text.matchAll(/\S+/g)) {
    const inside = read.some(([from, to]) => index < to && from < index + word.length);
    const latest = found.at(-1);
    if (latest?.read === inside) latest.words.push(word);
    else found.push({ read: inside, words: [word] });
  }
  return found;
}

/** What somebody said. The candidate's words are red where they sound read out, and green everywhere else. */
function Said({ line }: { line: SpeechEvent }) {
  if (line.speaker !== "candidate" || !line.read) return <p>{line.text}</p>;
  return (
    <p>
      {runs(line.text, line.read).map(({ read, words }, at) => (
        <Fragment key={at}>
          {at > 0 && " "}
          {read ? <mark className="read">{words.join(" ")}</mark> : <span className="natural">{words.join(" ")}</span>}
        </Fragment>
      ))}
    </p>
  );
}

/** The transcript, with moments worth checking shown where they happened. */
export function Transcript({
  events,
  interview,
  hostKey,
  follow,
}: {
  events: RecordEvent[];
  interview: InterviewInfo;
  hostKey: string;
  follow: boolean;
}) {
  const box = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const start = interview.startedAt ?? events[0]?.startMs ?? 0;

  useEffect(() => {
    if (follow && atEnd.current) box.current?.scrollTo({ top: box.current.scrollHeight });
  }, [events, follow]);

  let previous = "";
  const coloured = events.some((event) => !isFlag(event) && event.speaker === "candidate");
  return (
    <>
      {coloured && (
        <p className="key">
          <mark className="read">Sounds read out</mark> <span className="natural">No sign of reading</span>
        </p>
      )}
      <div
        className="transcript"
        ref={box}
        role="log"
        aria-label="Transcript"
        tabIndex={0}
        onScroll={(e) => {
          const el = e.currentTarget;
          atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
      >
        {events.map((event) => {
          const who = isFlag(event) ? "" : event.speaker;
          const showName = who !== "" && who !== previous;
          previous = who;
          return (
            <article key={event.id} className="entry" data-new-speaker={showName}>
              <time>{clock(placeMs(event) - start)}</time>
              <div>
                {showName && (
                  <p className="speaker">{who === "candidate" ? interview.candidate : "Interviewer"}</p>
                )}
                {isFlag(event) ? (
                  // Words that sound read out are highlighted where they were said, so the card needn't repeat them.
                  <FlagEntry flag={event} hostKey={hostKey} quoted={event.kind !== "read_out"} />
                ) : (
                  <Said line={event} />
                )}
              </div>
            </article>
          );
        })}
      </div>
    </>
  );
}

const CHECKS = [
  ["voices", "Room sound"],
  ["eyes", "Eye movement"],
  ["wording", "Wording"],
] as const;

const NEVER_RAN: CheckState = { state: "off", note: "Did not run" };
const NOT_RUNNING: CheckState = { state: "off", note: "Not running" };

/** During the call a check only counts as running while the observer is still reporting. */
export function CheckList({ interview, observing }: { interview: InterviewInfo; observing: boolean }) {
  return (
    <dl className="checks">
      {CHECKS.map(([key, label]) => {
        const known = interview.checks[key];
        const check = interview.endedAt ? (known ?? NEVER_RAN) : observing && known ? known : NOT_RUNNING;
        return (
          <div key={key} data-state={check.state}>
            <dt>{label}</dt>
            <dd>{check.note}</dd>
          </div>
        );
      })}
    </dl>
  );
}

/** A follow-up question, offered only when an answer sounded read out. */
export function AskNext({ events }: { events: RecordEvent[] }) {
  const [done, setDone] = useState<string[]>([]);
  const latest = events.filter(isFlag).filter((f) => f.followUp).at(-1);
  if (!latest || done.includes(latest.id)) return null;
  return (
    <aside className="ask" aria-live="polite">
      <p className="ask-label">Ask next, because that answer sounded read out</p>
      <p className="ask-question">{latest.followUp}</p>
      <button type="button" className="quiet" onClick={() => setDone([...done, latest.id])}>
        Done
      </button>
    </aside>
  );
}
