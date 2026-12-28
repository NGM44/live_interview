import { interviewByHostKey } from "@/lib/db";
import { sendObserver } from "@/lib/livekit";

export async function POST(_request: Request, { params }: { params: Promise<{ key: string }> }) {
  const interview = interviewByHostKey((await params).key);
  if (!interview || interview.endedAt) return Response.json({ error: "No call to observe." }, { status: 404 });
  await sendObserver(interview);
  return Response.json({ ok: true });
}
