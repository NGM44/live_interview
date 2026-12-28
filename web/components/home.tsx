"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { Setup } from "./setup";

/** The key inside whatever was typed or pasted: the whole link, or the code with any spacing. */
function joinKey(typed: string) {
  const inLink = typed.match(/\/join\/([\w-]+)/)?.[1];
  const letters = typed.toLowerCase().replace(/[^a-z]/g, "");
  const code = letters.length === 10 && `${letters.slice(0, 3)}-${letters.slice(3, 7)}-${letters.slice(7)}`;
  return inLink || code || typed.trim();
}

function Join() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function open(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const key = joinKey(String(new FormData(event.currentTarget).get("code")));
    setBusy(true);
    setProblem("");
    const response = await fetch(`/api/join/${encodeURIComponent(key)}`).catch(() => null);
    if (response?.ok) return router.push(`/join/${key}`);
    setBusy(false);
    setProblem(
      response?.status === 404
        ? "No interview has that code. Check it with your interviewer."
        : "That didn\u2019t work. Check your internet connection and try again.",
    );
  }

  return (
    <section>
      <h1>Join your interview</h1>
      <form onSubmit={open}>
        <label>
          Code or link from your interviewer
          <input name="code" required autoComplete="off" autoCapitalize="none" spellCheck={false} placeholder="abc-defg-hjk" />
        </label>
        <button type="submit" className="primary" disabled={busy}>
          {busy ? "Opening\u2026" : "Continue"}
        </button>
        {problem && (
          <p className="error" role="alert">
            {problem}
          </p>
        )}
      </form>
    </section>
  );
}

const SIDES = [
  ["hirer", "Hirer"],
  ["candidate", "Candidate"],
] as const;

export function Home() {
  const [side, setSide] = useState<"hirer" | "candidate">("hirer");
  return (
    <main className="home">
      <fieldset className="side">
        <legend>I am the</legend>
        {SIDES.map(([value, label]) => (
          <label key={value}>
            <input type="radio" name="side" checked={side === value} onChange={() => setSide(value)} />
            {label}
          </label>
        ))}
      </fieldset>
      {side === "hirer" ? <Setup /> : <Join />}
    </main>
  );
}
