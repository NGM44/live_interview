import { markOnce, openRecord, saveChecks, saveEvent } from "@/lib/db";
import { fromObserver } from "@/lib/observer-auth";
import type { Checks, RecordEvent } from "@/lib/types";

type Body = { interviewId: string; events?: RecordEvent[]; checks?: Checks; started?: boolean };

export async function POST(request: Request) {
  if (!fromObserver(request)) return Response.json({ error: "Not allowed." }, { status: 401 });
  const body = (await request.json()) as Body;
  const interview = openRecord(body.interviewId);
  if (!interview) return Response.json({ error: "No open record for this interview." }, { status: 404 });

  if (body.started) markOnce(interview.id, "started_at");
  if (body.checks) saveChecks(interview.id, body.checks);
  for (const event of body.events ?? []) saveEvent(interview.id, event);
  return Response.json({ ok: true });
}
