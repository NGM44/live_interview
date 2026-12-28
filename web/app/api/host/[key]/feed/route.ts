import { eventsAfter, interviewByHostKey } from "@/lib/db";
import type { Feed } from "@/lib/types";

// The observer reports every 5 seconds.
const OBSERVER_QUIET_MS = 13_000;

export async function GET(request: Request, { params }: { params: Promise<{ key: string }> }) {
  const interview = interviewByHostKey((await params).key);
  if (!interview) return Response.json({ error: "Interview not found." }, { status: 404 });

  const after = Number(new URL(request.url).searchParams.get("after")) || 0;
  const { id: _id, hostKey: _hostKey, observerSeenAt, ...info } = interview;
  const observing = observerSeenAt !== null && Date.now() - observerSeenAt < OBSERVER_QUIET_MS;
  const feed: Feed = { interview: info, observing, ...eventsAfter(interview.id, after) };
  return Response.json(feed);
}
