import { join } from "node:path";
import { DATA_DIR } from "./db";

/** Clip names come from the observer; anything that isn't a plain file name is refused. */
export function clipPath(interviewId: string, name: string) {
  return /^[a-z0-9-]+\.wav$/.test(name) ? join(DATA_DIR, "clips", interviewId, name) : null;
}
