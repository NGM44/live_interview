import { randomBytes, randomInt, randomUUID } from "node:crypto";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import type { Checks, InterviewInfo, RecordEvent } from "./types";

export const DATA_DIR = process.env.DATA_DIR ?? join(process.cwd(), "..", "data");

// Kept on globalThis so hot reload in dev doesn't open a new handle each time.
const shared = globalThis as { __interviewDb?: DatabaseSync };

function db(): DatabaseSync {
  if (!shared.__interviewDb) {
    mkdirSync(DATA_DIR, { recursive: true });
    const handle = new DatabaseSync(join(DATA_DIR, "interviews.db"));
    handle.exec(`
      pragma journal_mode = wal;
      create table if not exists interviews (
        id text primary key,
        host_key text not null unique,
        join_key text not null unique,
        role text not null,
        topics text not null,
        candidate text not null,
        created_at integer not null,
        consent_at integer,
        started_at integer,
        ended_at integer,
        observer_seen_at integer,
        checks text not null default '{}'
      );
      create table if not exists events (
        interview_id text not null references interviews(id),
        id text not null,
        rev integer not null,
        start_ms integer not null,
        data text not null,
        primary key (interview_id, id)
      );
      create index if not exists events_by_rev on events (interview_id, rev);
    `);
    shared.__interviewDb = handle;
  }
  return shared.__interviewDb;
}

export type Interview = InterviewInfo & { id: string; hostKey: string; observerSeenAt: number | null };

type Row = Record<string, string | number | null>;

function toInterview(row: Row | undefined): Interview | null {
  if (!row) return null;
  return {
    id: row.id as string,
    hostKey: row.host_key as string,
    joinKey: row.join_key as string,
    role: row.role as string,
    topics: row.topics as string,
    candidate: row.candidate as string,
    createdAt: row.created_at as number,
    consentAt: row.consent_at as number | null,
    startedAt: row.started_at as number | null,
    endedAt: row.ended_at as number | null,
    observerSeenAt: row.observer_seen_at as number | null,
    checks: JSON.parse(row.checks as string) as Checks,
  };
}

const newKey = () => randomBytes(16).toString("base64url");

// Short enough to read out or type, without letters that look alike. There are 40 trillion of them.
const CODE_LETTERS = "abcdefghjkmnpqrstuvwxyz";
const newCode = () =>
  [3, 4, 3].map((length) => Array.from({ length }, () => CODE_LETTERS[randomInt(CODE_LETTERS.length)]).join("")).join("-");

export function createInterview(input: { role: string; topics: string; candidate: string }) {
  const keys = { id: randomUUID(), hostKey: newKey(), joinKey: newCode() };
  db()
    .prepare(
      `insert into interviews (id, host_key, join_key, role, topics, candidate, created_at)
       values (?, ?, ?, ?, ?, ?, ?)`,
    )
    .run(keys.id, keys.hostKey, keys.joinKey, input.role, input.topics, input.candidate, Date.now());
  return keys;
}

export function interviewByHostKey(key: string) {
  return toInterview(db().prepare("select * from interviews where host_key = ?").get(key) as Row);
}

export function interviewByJoinKey(key: string) {
  return toInterview(db().prepare("select * from interviews where join_key = ?").get(key) as Row);
}

// Writing down the last words takes a moment, or minutes on a busy computer. The observer reports all the while.
const FINISHING_MS = 60_000;

/** The interview the observer is reporting on, unless its record is closed. */
export function openRecord(id: string) {
  const interview = toInterview(db().prepare("select * from interviews where id = ?").get(id) as Row);
  if (!interview?.endedAt) return interview;
  const latest = Math.max(interview.endedAt, interview.observerSeenAt ?? 0);
  return Date.now() - latest > FINISHING_MS ? null : interview;
}

/** Records the first time something happened; later calls leave it unchanged. */
export function markOnce(id: string, column: "consent_at" | "started_at" | "ended_at") {
  db()
    .prepare(`update interviews set ${column} = coalesce(${column}, ?) where id = ?`)
    .run(Date.now(), id);
}

/** The observer sends this every few seconds, so it doubles as its sign of life. */
export function saveChecks(id: string, checks: Checks) {
  db()
    .prepare("update interviews set checks = ?, observer_seen_at = ? where id = ?")
    .run(JSON.stringify(checks), Date.now(), id);
}

/** Saves an event, or replaces it when the observer learns more about the same moment. */
export function saveEvent(interviewId: string, event: RecordEvent) {
  db()
    .prepare(
      `insert into events (interview_id, id, rev, start_ms, data)
       values (:iv, :id, (select coalesce(max(rev), 0) + 1 from events where interview_id = :iv), :start, :data)
       on conflict (interview_id, id) do update set
         rev = excluded.rev, start_ms = excluded.start_ms, data = excluded.data`,
    )
    .run({ iv: interviewId, id: event.id, start: event.startMs, data: JSON.stringify(event) });
}

export function eventsAfter(interviewId: string, rev: number) {
  const rows = db()
    .prepare("select rev, data from events where interview_id = ? and rev > ? order by rev")
    .all(interviewId, rev) as { rev: number; data: string }[];
  return {
    events: rows.map((row) => JSON.parse(row.data) as RecordEvent),
    rev: rows.at(-1)?.rev ?? rev,
  };
}
