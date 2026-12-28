import { mkdir, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import { clipPath } from "@/lib/clips";
import { openRecord } from "@/lib/db";
import { fromObserver } from "@/lib/observer-auth";

export async function PUT(request: Request) {
  if (!fromObserver(request)) return Response.json({ error: "Not allowed." }, { status: 401 });
  const query = new URL(request.url).searchParams;
  const interview = openRecord(query.get("interview") ?? "");
  const path = interview && clipPath(interview.id, query.get("name") ?? "");
  if (!path) return Response.json({ error: "Clip not accepted." }, { status: 400 });
  await mkdir(dirname(path), { recursive: true });
  await writeFile(path, Buffer.from(await request.arrayBuffer()));
  return Response.json({ ok: true });
}
