import { timingSafeEqual } from "node:crypto";

/** The observer runs as a separate process and proves itself with a shared secret. */
export function fromObserver(request: Request) {
  const secret = process.env.OBSERVER_SECRET;
  if (!secret) throw new Error("Set OBSERVER_SECRET (see .env.example).");
  const given = Buffer.from(request.headers.get("authorization") ?? "");
  const expected = Buffer.from(`Bearer ${secret}`);
  return given.length === expected.length && timingSafeEqual(given, expected);
}
