export type Speaker = "interviewer" | "candidate";

export type FlagKind = "second_voice" | "voice_changed" | "read_out" | "left_window";

/** One line of the transcript. It grows while the speaker carries on after a short pause. */
export type SpeechEvent = {
  id: string;
  type: "speech";
  startMs: number;
  endMs: number;
  speaker: Speaker;
  text: string;
  /** The parts that sound read out, as character positions in the text. Only the candidate's words are checked. */
  read?: [from: number, to: number][];
};

/** A moment worth checking. Evidence only: it never carries a score or a verdict. */
export type FlagEvent = {
  id: string;
  type: "flag";
  startMs: number;
  endMs: number;
  kind: FlagKind;
  title: string;
  reasons: string[];
  quote?: string;
  clip?: string;
  followUp?: string;
};

export type RecordEvent = SpeechEvent | FlagEvent;

/** What each check is doing right now, so "no flags" is never mistaken for "all clear". */
export type CheckState = { state: "on" | "waiting" | "off"; note: string };
export type Checks = Partial<Record<"voices" | "eyes" | "wording", CheckState>> & {
  /** Both microphones pick up the same voice, so the candidate's copy is dropped as an echo. */
  sameVoice?: boolean;
  /** The call is over, but the observer is still writing down the end of it. */
  stillWriting?: boolean;
};

export type InterviewInfo = {
  role: string;
  topics: string;
  candidate: string;
  joinKey: string;
  createdAt: number;
  consentAt: number | null;
  startedAt: number | null;
  endedAt: number | null;
  checks: Checks;
};

/** `observing` is false when the observer never joined, or has gone quiet. */
export type Feed = { interview: InterviewInfo; observing: boolean; events: RecordEvent[]; rev: number };

/** One look at the candidate's eyes, sent straight to the interviewer during the call and never saved. */
export type EyesNow = {
  /** When this was seen, by the observer's clock. */
  at: number;
  /** Degrees to the side of where they usually look. */
  x: number;
  /** "hidden" means their face is out of view. */
  look: "screen" | "down" | "away" | "hidden";
  /** Lines of text their eyes seem to have followed just now, or 0. */
  lines: number;
};
