import { interviewByHostKey, markOnce } from "@/lib/db";
import { closeRoom } from "@/lib/livekit";

export async function POST(_request: Request, { params }: { params: Promise<{ key: string }> }) {
  const interview = interviewByHostKey((await params).key);
  if (!interview) return Response.json({ error: "Interview not found." }, { status: 404 });
  markOnce(interview.id, "ended_at");
  await closeRoom(interview.id);
  return Response.json({ ok: true });
}
