// Who can see and change an interview. Runs the built app with its own empty database.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { DatabaseSync } from "node:sqlite";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";

const PORT = 3990;
const SECRET = "test-secret";
const data = mkdtempSync(join(tmpdir(), "interview-test-"));
let app;

// Stands in for the call server: remembers what it was asked, and lists the observers it was told about.
const asked = [];
let observersSentAt = [];
const calls = createServer((request, response) => {
  asked.push(request.url.split("/").at(-1));
  const jobs = observersSentAt.map((ms) => ({ id: "job", state: { startedAt: `${ms}000000` } }));
  const answer = request.url.endsWith("ListDispatch") ? { agentDispatches: [{ id: "sent", state: { jobs } }] } : {};
  response.setHeader("content-type", "application/json").end(JSON.stringify(answer));
});

const api = async (path, { body, headers, ...options } = {}) => {
  const response = await fetch(`http://127.0.0.1:${PORT}/api${path}`, {
    ...options,
    headers,
    body: body && !(body instanceof Uint8Array) ? JSON.stringify(body) : body,
  });
  const json = response.headers.get("content-type")?.includes("json");
  return { status: response.status, body: json ? await response.json() : Buffer.from(await response.arrayBuffer()) };
};
const post = (path, body = {}, headers) => api(path, { method: "POST", body, headers });
const observer = { authorization: `Bearer ${SECRET}` };
const payload = (token) => JSON.parse(Buffer.from(token.split(".")[1], "base64url"));

async function newInterview() {
  const { body } = await post("/interviews", { role: "Tester", candidate: "Sam", topics: "Secret topic" });
  const { body: joined } = await post(`/join/${body.joinKey}/token`, { consent: true });
  return { ...body, id: payload(joined.token).video.room };
}

before(async () => {
  await new Promise((ready) => calls.listen(0, "127.0.0.1", ready));
  app = spawn("node_modules/.bin/next", ["start", "-H", "127.0.0.1", "-p", String(PORT)], {
    env: {
      ...process.env,
      DATA_DIR: data,
      OBSERVER_SECRET: SECRET,
      LIVEKIT_URL: `ws://127.0.0.1:${calls.address().port}`,
      LIVEKIT_API_KEY: "key",
      LIVEKIT_API_SECRET: "a-secret-that-is-long-enough-to-sign",
      WORDING_CHECK: "basic",
    },
    stdio: "ignore",
  });
  for (let tries = 0; tries < 100; tries++) {
    if (await fetch(`http://127.0.0.1:${PORT}`).then((r) => r.ok, () => false)) return;
    await new Promise((later) => setTimeout(later, 100));
  }
  throw new Error("The app did not start.");
});

after(() => {
  app?.kill();
  calls.close();
  rmSync(data, { recursive: true, force: true });
});

test("an interview needs a role and a name", async () => {
  assert.equal((await post("/interviews", { role: "Tester", candidate: " " })).status, 400);
  assert.equal((await post("/interviews", { role: "Tester", candidate: "Sam" })).status, 200);
});

test("the candidate's link never opens the interviewer's side", async () => {
  const { joinKey, hostKey } = await newInterview();
  assert.equal((await api(`/host/${joinKey}/feed`)).status, 404);
  assert.equal((await post(`/host/${joinKey}/token`)).status, 404);
  assert.equal((await post(`/host/${joinKey}/end`)).status, 404);
  assert.equal((await api(`/join/${hostKey}`)).status, 404);
});

test("the candidate isn't told the topics, not even inside their call token", async () => {
  const { joinKey } = await newInterview();
  const info = await api(`/join/${joinKey}`);
  assert.deepEqual(info.body, { role: "Tester", candidate: "Sam", ended: false, sharedWithClaude: false });
  const { body } = await post(`/join/${joinKey}/token`, { consent: true });
  assert.equal(payload(body.token).sub, "candidate");
  assert.ok(!JSON.stringify(payload(body.token)).includes("Secret topic"));
});

test("nobody joins as the candidate without agreeing first", async () => {
  const { joinKey } = await newInterview();
  assert.equal((await post(`/join/${joinKey}/token`)).status, 403);
  assert.equal((await post(`/join/${joinKey}/token`, { consent: "yes" })).status, 403);
});

test("the candidate's code is short enough to say out loud", async () => {
  const { joinKey, hostKey } = await newInterview();
  assert.match(joinKey, /^[a-z]{3}-[a-z]{4}-[a-z]{3}$/);
  assert.ok(hostKey.length > 20);
  assert.equal((await api("/join/abc-defg-hjk")).status, 404);
});

test("only the observer can ask for the topics", async () => {
  const { id, hostKey } = await newInterview();
  assert.equal((await api(`/observer/interview?id=${id}`)).status, 401);
  const known = await api(`/observer/interview?id=${id}`, { headers: observer });
  assert.deepEqual(known.body, { role: "Tester", topics: "Secret topic", candidate: "Sam" });
  assert.equal((await api(`/observer/interview?id=${hostKey}`, { headers: observer })).status, 404);
  assert.equal((await api("/observer/interview", { headers: observer })).status, 404);
});

test("only the observer can write to the record", async () => {
  const { id, hostKey } = await newInterview();
  const line = { id: "line-1", type: "speech", speaker: "candidate", startMs: 1, endMs: 2, text: "Hello" };
  const report = { interviewId: id, events: [line] };
  assert.equal((await post("/observer/events", report)).status, 401);
  assert.equal((await post("/observer/events", report, { authorization: "Bearer wrong-secret" })).status, 401);
  assert.equal((await api(`/host/${hostKey}/feed`)).body.events.length, 0);
  assert.equal((await post("/observer/events", report, observer)).status, 200);

  const first = (await api(`/host/${hostKey}/feed`)).body;
  assert.deepEqual(first.events, [line]);
  assert.equal(first.interview.hostKey, undefined);

  await post("/observer/events", { interviewId: id, events: [{ ...line, text: "Hello there" }] }, observer);
  const changes = (await api(`/host/${hostKey}/feed?after=${first.rev}`)).body;
  assert.deepEqual(changes.events.map((event) => event.text), ["Hello there"]);
  assert.equal((await api(`/host/${hostKey}/feed?after=${changes.rev}`)).body.events.length, 0);
});

test("clips open only from the interviewer's link", async () => {
  const [mine, other] = [await newInterview(), await newInterview()];
  const save = (name, headers = observer) =>
    api(`/observer/clips?interview=${mine.id}&name=${encodeURIComponent(name)}`, {
      method: "PUT",
      headers,
      body: new Uint8Array([1, 2, 3]),
    });
  assert.equal((await save("clip-1.wav", {})).status, 401);
  assert.equal((await save("../../escape.wav")).status, 400);
  assert.equal((await save("clip-1.wav")).status, 200);
  assert.deepEqual([...(await api(`/host/${mine.hostKey}/clips/clip-1.wav`)).body], [1, 2, 3]);
  assert.equal((await api(`/host/${other.hostKey}/clips/clip-1.wav`)).status, 404);
  assert.equal((await api(`/host/${mine.joinKey}/clips/clip-1.wav`)).status, 404);
  assert.equal((await api(`/host/${mine.hostKey}/clips/${encodeURIComponent("../../interviews.db")}`)).status, 404);
});

test("another observer is sent only when none is on its way", async () => {
  const { hostKey, joinKey } = await newInterview();
  const sends = async (sentAt) => {
    [observersSentAt, asked.length] = [sentAt, 0];
    assert.equal((await post(`/host/${hostKey}/observer`)).status, 200);
    return asked.includes("CreateDispatch");
  };
  assert.equal(await sends([]), true);
  assert.equal(await sends([Date.now() - 10_000]), false);
  assert.equal(await sends([Date.now() - 600_000]), true);
  assert.equal(await sends([Date.now() - 600_000, Date.now() - 10_000]), false);
  assert.equal((await post(`/host/${joinKey}/observer`)).status, 404);
});

test("ending closes the interview, and its record once the observer is done", async () => {
  const { id, hostKey, joinKey } = await newInterview();
  assert.equal((await post(`/host/${hostKey}/end`)).status, 200);
  assert.equal((await post(`/host/${hostKey}/token`)).status, 410);
  assert.equal((await post(`/join/${joinKey}/token`, { consent: true })).status, 410);
  assert.equal((await api(`/join/${joinKey}`)).body.ended, true);

  const line = { id: "line-1", type: "speech", speaker: "candidate", startMs: 1, endMs: 2, text: "Last words" };
  assert.equal((await post("/observer/events", { interviewId: id, events: [line] }, observer)).status, 200);
  const db = new DatabaseSync(join(data, "interviews.db"));
  const pretend = (column, secondsAgo) =>
    db.prepare(`update interviews set ${column} = ? where id = ?`).run(Date.now() - secondsAgo * 1000, id);
  const write = async (lineId) =>
    (await post("/observer/events", { interviewId: id, events: [{ ...line, id: lineId }] }, observer)).status;

  // On a busy computer the observer can still be writing long after the call.
  pretend("ended_at", 300);
  pretend("observer_seen_at", 5);
  assert.equal(await write("line-2"), 200);
  pretend("observer_seen_at", 61);
  assert.equal(await write("line-3"), 404);
  db.close();
  assert.equal((await api(`/host/${hostKey}/feed`)).body.events.length, 2);
});
