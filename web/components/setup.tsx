"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";

type Saved = { hostKey: string; role: string; candidate: string; createdAt: number };

// There are no accounts yet, so this browser remembers the interviews it created.
const STORE = "interviews";

function savedInterviews(): Saved[] {
  try {
    return JSON.parse(localStorage.getItem(STORE) ?? "[]");
  } catch {
    return [];
  }
}

export function Setup() {
  const router = useRouter();
  const [saved, setSaved] = useState<Saved[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  useEffect(() => setSaved(savedInterviews()), []);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
    setBusy(true);
    setProblem("");
    try {
      const response = await fetch("/api/interviews", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(form),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error);
      const entry = { hostKey: body.hostKey, role: form.role, candidate: form.candidate, createdAt: Date.now() };
      localStorage.setItem(STORE, JSON.stringify([entry, ...savedInterviews()]));
      router.push(`/host/${body.hostKey}`);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "The interview could not be created. Try again.");
      setBusy(false);
    }
  }

  return (
    <>
      <section>
        <h1>Set up an interview</h1>
        <form onSubmit={create}>
          <label>
            Candidate&rsquo;s name
            <input name="candidate" required maxLength={80} autoComplete="off" />
          </label>
          <label>
            Role
            <input name="role" required maxLength={120} placeholder="Backend engineer" />
          </label>
          <label>
            Topics to cover <span>(optional, only you see these)</span>
            <textarea name="topics" rows={4} maxLength={2000} placeholder="Caching, database indexes, system design" />
            <small>Names and technical words you list here are also transcribed more accurately.</small>
          </label>
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "Creating\u2026" : "Create interview"}
          </button>
          {problem && (
            <p className="error" role="alert">
              {problem}
            </p>
          )}
        </form>
      </section>
      {saved.length > 0 && (
        <section>
          <h2>Your interviews</h2>
          <ul className="saved">
            {saved.map((interview) => (
              <li key={interview.hostKey}>
                <Link href={`/host/${interview.hostKey}`}>
                  <strong>{interview.candidate}</strong>
                  <span>{interview.role}</span>
                  <time dateTime={new Date(interview.createdAt).toISOString()}>
                    {new Date(interview.createdAt).toLocaleDateString(undefined, { day: "numeric", month: "short" })}
                  </time>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
