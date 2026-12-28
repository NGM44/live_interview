"use client";

import { useEffect, useRef, useState } from "react";
import type { EyesNow } from "@/lib/types";
import { useObserver } from "./live";

const SPAN_MS = 20_000;
/** Inside the band counts as looking at the screen. The observer uses the same limit. */
const SCREEN_DEGREES = 20;
const EDGE_DEGREES = 40;

const LABELS = {
  screen: "On the screen",
  down: "Looking down",
  away: "Looking away",
  hidden: "Face not in view",
  reading: "Following lines of text",
  off: "Waiting for video",
};

/** How far from the middle to draw a look, from -1 to 1. Anything off the screen leaves the band. */
function height({ look, x }: EyesNow) {
  const side = Math.max(-1, Math.min(1, x / EDGE_DEGREES));
  if (look === "screen") return side;
  if (look === "away") return Math.abs(x) > SCREEN_DEGREES ? side : -1;
  return 1;
}

/** The candidate's eye movement as it happens: green on the screen, red when they look away. */
export function EyeLine() {
  const canvas = useRef<HTMLCanvasElement>(null);
  const looks = useRef<EyesNow[]>([]);
  const heard = useRef({ at: 0, behind: Number.POSITIVE_INFINITY });
  const [state, setState] = useState<keyof typeof LABELS>("off");

  useObserver<EyesNow>("eyes", (look) => {
    const now = Date.now();
    // The observer's clock may differ from this one, and the quickest message shows by how much.
    heard.current = { at: now, behind: Math.min(heard.current.behind + 1, now - look.at) };
    looks.current = [...looks.current.filter((old) => old.at > look.at - SPAN_MS - 1000 && old.at < look.at), look];
    setState(look.look === "screen" && look.lines > 0 ? "reading" : look.look);
  });

  useEffect(() => {
    const element = canvas.current;
    const pen = element?.getContext("2d");
    if (!element || !pen) return;
    const colour = (name: string) => getComputedStyle(element).getPropertyValue(name);
    const [green, red, redWash, yellowWash, band] = ["--on", "--off", "--off-wash", "--lines-wash", "--band"].map(colour);
    let frame = 0;

    const draw = () => {
      frame = requestAnimationFrame(draw);
      const now = Date.now();
      if (now - heard.current.at > 1500) setState("off");

      const { clientWidth: wide, clientHeight: tall } = element;
      const scale = window.devicePixelRatio;
      if (element.width !== Math.round(wide * scale) || element.height !== Math.round(tall * scale)) {
        element.width = Math.round(wide * scale);
        element.height = Math.round(tall * scale);
      }
      pen.setTransform(scale, 0, 0, scale, 0, 0);
      pen.clearRect(0, 0, wide, tall);

      const newest = now - heard.current.behind;
      const across = (look: EyesNow) => wide - ((newest - look.at) / SPAN_MS) * wide;
      const down = (look: EyesNow) => tall / 2 + height(look) * (tall / 2 - 3);
      const inBand = (SCREEN_DEGREES / EDGE_DEGREES) * (tall / 2 - 3);
      const steps = looks.current.slice(1).map((look, i) => [looks.current[i], look] as const);
      const joined = steps.filter(([before, look]) => look.at - before.at < 1000);

      pen.fillStyle = band;
      pen.fillRect(0, tall / 2 - inBand, wide, 2 * inBand);
      for (const [before, look] of joined) {
        const wash = look.look !== "screen" ? redWash : look.lines > 0 ? yellowWash : "";
        if (!wash) continue;
        pen.fillStyle = wash;
        pen.fillRect(across(before), 0, across(look) - across(before), tall);
      }
      pen.lineJoin = pen.lineCap = "round";
      for (const [before, look] of joined) {
        pen.strokeStyle = look.look === "screen" ? green : red;
        pen.lineWidth = look.look === "screen" ? 2 : 3.5;
        pen.beginPath();
        pen.moveTo(across(before), down(before));
        pen.lineTo(across(look), down(look));
        pen.stroke();
      }
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, []);

  return (
    <div className="eyes" data-state={state}>
      <p>
        Eye movement <strong>{LABELS[state]}</strong>
      </p>
      <canvas ref={canvas} role="img" aria-label="Eye movement over the last 20 seconds. Inside the band is on the screen." />
    </div>
  );
}
