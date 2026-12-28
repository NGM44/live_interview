import { openRecord } from "@/lib/db";
import { fromObserver } from "@/lib/observer-auth";

/** What the interview is about and with whom, so the observer knows which names and terms to expect. */
export async function GET(request: Request) {
  if (!fromObserver(request)) return Response.json({ error: "Not allowed." }, { status: 401 });
  const interview = openRecord(new URL(request.url).searchParams.get("id") ?? "");
  if (!interview) return Response.json({ error: "No open record for this interview." }, { status: 404 });
  const { role, topics, candidate } = interview;
  return Response.json({ role, topics, candidate });
}
