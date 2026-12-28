import { interviewByJoinKey, markOnce } from "@/lib/db";
import { joinToken } from "@/lib/livekit";

export async function POST(request: Request, { params }: { params: Promise<{ key: string }> }) {
  const interview = interviewByJoinKey((await params).key);
  if (!interview) return Response.json({ error: "Interview not found." }, { status: 404 });
  if (interview.endedAt) return Response.json({ error: "This interview has ended." }, { status: 410 });

  const { consent } = await request.json().catch(() => ({}));
  if (consent !== true) {
    return Response.json({ error: "Please agree to the recording and checks to join." }, { status: 403 });
  }
  markOnce(interview.id, "consent_at");
  return Response.json(await joinToken(interview, "candidate", interview.candidate));
}
