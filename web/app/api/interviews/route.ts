import { createInterview } from "@/lib/db";

const text = (value: unknown, max: number) =>
  typeof value === "string" ? value.trim().slice(0, max) : "";

export async function POST(request: Request) {
  const body = await request.json().catch(() => ({}));
  const role = text(body.role, 120);
  const candidate = text(body.candidate, 80);
  if (!role || !candidate) {
    return Response.json({ error: "Add the role and the candidate's name." }, { status: 400 });
  }
  const { hostKey, joinKey } = createInterview({ role, candidate, topics: text(body.topics, 2000) });
  return Response.json({ hostKey, joinKey });
}
