import { interviewByHostKey } from "@/lib/db";
import { joinToken } from "@/lib/livekit";

export async function POST(_request: Request, { params }: { params: Promise<{ key: string }> }) {
  const interview = interviewByHostKey((await params).key);
  if (!interview) return Response.json({ error: "Interview not found." }, { status: 404 });
  if (interview.endedAt) return Response.json({ error: "This interview has ended." }, { status: 410 });
  return Response.json(await joinToken(interview, "interviewer", "Interviewer"));
}
