import { interviewByJoinKey } from "@/lib/db";

/** Only what the candidate needs to see. Topics and checks stay with the interviewer. */
export async function GET(_request: Request, { params }: { params: Promise<{ key: string }> }) {
  const interview = interviewByJoinKey((await params).key);
  if (!interview) return Response.json({ error: "Interview not found." }, { status: 404 });
  return Response.json({
    role: interview.role,
    candidate: interview.candidate,
    ended: interview.endedAt !== null,
    sharedWithClaude: process.env.WORDING_CHECK === "claude",
  });
}
