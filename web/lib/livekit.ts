import {
  AccessToken,
  AgentDispatchClient,
  RoomAgentDispatch,
  RoomConfiguration,
  RoomServiceClient,
} from "livekit-server-sdk";
import type { Interview } from "./db";
import type { Speaker } from "./types";

function config() {
  const { LIVEKIT_URL: url, LIVEKIT_API_KEY: key, LIVEKIT_API_SECRET: secret } = process.env;
  if (!url || !key || !secret) {
    throw new Error("Set LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET (see .env.example).");
  }
  return { url, key, secret };
}

const OBSERVER = "interview-observer";

/** The candidate can read this in their token, so the observer asks the web app for the rest. */
const briefing = (interview: Interview) => JSON.stringify({ interviewId: interview.id });

/** The interview id is the room name. LiveKit logs room names, so no personal details go in it. */
export async function joinToken(interview: Interview, speaker: Speaker, name: string) {
  const { url, key, secret } = config();
  const token = new AccessToken(key, secret, { identity: speaker, name, ttl: "4h" });
  token.addGrant({
    room: interview.id,
    roomJoin: true,
    canPublish: true,
    canSubscribe: true,
    // Lets the candidate's browser tell the observer whether its microphone is filtered.
    canUpdateOwnMetadata: speaker === "candidate",
  });
  // Whoever joins first creates the room, and that brings the observer in with them.
  token.roomConfig = new RoomConfiguration({
    emptyTimeout: 10 * 60,
    departureTimeout: 2 * 60,
    agents: [new RoomAgentDispatch({ agentName: OBSERVER, metadata: briefing(interview) })],
  });
  return { url, token: await token.toJwt() };
}

// On a slow computer, an observer can need this long to load its models and join.
const OBSERVER_LOADING_MS = 45_000;

/** Sends in an observer, unless one is still on its way. It takes the place of one that went quiet. */
export async function sendObserver(interview: Interview) {
  const { url, key, secret } = config();
  const dispatch = new AgentDispatchClient(url.replace(/^ws/, "http"), key, secret);
  const jobs = (await dispatch.listDispatch(interview.id)).flatMap((sent) => sent.state?.jobs ?? []);
  const sentNs = Math.max(0, ...jobs.map((job) => Number(job.state?.startedAt ?? 0)));
  if (Date.now() - sentNs / 1e6 < OBSERVER_LOADING_MS) return;
  await dispatch.createDispatch(interview.id, OBSERVER, { metadata: briefing(interview) });
}

export async function closeRoom(interviewId: string) {
  const { url, key, secret } = config();
  const rooms = new RoomServiceClient(url.replace(/^ws/, "http"), key, secret);
  const open = await rooms.listRooms([interviewId]);
  if (open.length > 0) await rooms.deleteRoom(interviewId);
}
