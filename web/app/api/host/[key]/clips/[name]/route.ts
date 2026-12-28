import { readFile } from "node:fs/promises";
import { interviewByHostKey } from "@/lib/db";
import { clipPath } from "@/lib/clips";

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ key: string; name: string }> },
) {
  const { key, name } = await params;
  const interview = interviewByHostKey(key);
  const path = interview && clipPath(interview.id, name);
  const audio = path && (await readFile(path).catch(() => null));
  if (!audio) return Response.json({ error: "Clip not found." }, { status: 404 });
  return new Response(new Uint8Array(audio), {
    headers: { "content-type": "audio/wav", "cache-control": "private, max-age=3600" },
  });
}
