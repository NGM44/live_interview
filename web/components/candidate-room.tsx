"use client";

import { LiveKitRoom, RoomAudioRenderer, useRoomContext } from "@livekit/components-react";
import { AudioPresets, type LocalTrackPublication, type RoomOptions, RoomEvent, Track, VideoPresets } from "livekit-client";
import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { post } from "./post";
import { closedBecause, Stage } from "./stage";

/**
 * Browsers and LiveKit remove background voices by default, which would delete the sound
 * of someone helping in the room. Everything that filters or drops quiet audio is off here.
 * Echo cancellation stays on so the interviewer's voice doesn't come back through the speakers.
 */
const CALL_OPTIONS: RoomOptions = {
  audioCaptureDefaults: {
    echoCancellation: true,
    autoGainControl: true,
    noiseSuppression: false,
    voiceIsolation: false,
  },
  videoCaptureDefaults: { resolution: VideoPresets.h720.resolution },
  publishDefaults: { dtx: false, audioPreset: AudioPresets.musicHighQuality },
};

/** Tells the observer things only this browser knows: mic filtering, and leaving the window. */
function ClientReports({ choosingScreen }: { choosingScreen: RefObject<boolean> }) {
  const room = useRoomContext();

  useEffect(() => {
    const onPublished = (publication: LocalTrackPublication) => {
      if (publication.source !== Track.Source.Microphone || !publication.track) return;
      const settings = publication.track.mediaStreamTrack.getSettings() as MediaTrackSettings & {
        voiceIsolation?: boolean;
      };
      const filtered = Boolean(settings.noiseSuppression || settings.voiceIsolation);
      void room.localParticipant.setAttributes({ micFiltered: filtered ? "yes" : "no" });
    };
    room.on(RoomEvent.LocalTrackPublished, onPublished);
    return () => {
      room.off(RoomEvent.LocalTrackPublished, onPublished);
    };
  }, [room]);

  useEffect(() => {
    let leftAt: number | null = null;
    let sentAt = 0;

    const check = () => {
      const now = Date.now();
      const away = document.visibilityState === "hidden" || !document.hasFocus();
      // While sharing their screen, other windows are expected and the interviewer can see them.
      if (room.localParticipant.isScreenShareEnabled || choosingScreen.current) {
        leftAt = null;
        return;
      }
      if (away && leftAt === null) leftAt = now;
      if (leftAt === null) return;

      const ms = now - leftAt;
      const report = ms >= 2000 && (!away || now - sentAt > 5000);
      if (report) {
        sentAt = now;
        const message = JSON.stringify({ type: "left_window", id: `left-${leftAt}`, ms, back: !away });
        void room.localParticipant.publishData(new TextEncoder().encode(message), {
          reliable: true,
          topic: "client",
        });
      }
      if (!away) leftAt = null;
    };

    const timer = setInterval(check, 1000);
    window.addEventListener("focus", check);
    window.addEventListener("blur", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", check);
      window.removeEventListener("blur", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [room, choosingScreen]);

  return null;
}

/** Shows the candidate their own camera and mic level before they join. */
function Preview({ onReady }: { onReady: (problem: string) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const meter = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    let stream: MediaStream | undefined;
    let context: AudioContext | undefined;
    let frame = 0;
    let closed = false;

    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: { width: 1280, height: 720 } });
      } catch {
        return onReady("Allow your camera and microphone in the browser's address bar, then reload this page.");
      }
      if (closed) return stream.getTracks().forEach((t) => t.stop());
      if (video.current) video.current.srcObject = stream;
      onReady("");

      context = new AudioContext();
      const analyser = context.createAnalyser();
      context.createMediaStreamSource(stream).connect(analyser);
      const samples = new Float32Array(analyser.fftSize);
      const draw = () => {
        analyser.getFloatTimeDomainData(samples);
        const level = Math.sqrt(samples.reduce((sum, s) => sum + s * s, 0) / samples.length);
        meter.current?.style.setProperty("--level", String(Math.min(1, level * 8)));
        frame = requestAnimationFrame(draw);
      };
      draw();
    })();

    return () => {
      closed = true;
      cancelAnimationFrame(frame);
      void context?.close();
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, [onReady]);

  return (
    <div className="preview">
      <video ref={video} autoPlay playsInline muted className="mirror" />
      <p>
        Microphone <span className="meter" ref={meter} aria-hidden="true" />
      </p>
    </div>
  );
}

type Call = { url: string; token: string };
type Info = { role: string; candidate: string; ended: boolean; sharedWithClaude: boolean };

export function CandidateRoom({ joinKey }: { joinKey: string }) {
  const [info, setInfo] = useState<Info | null>(null);
  const [missing, setMissing] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [device, setDevice] = useState<string | null>(null);
  const [problem, setProblem] = useState("");
  const [call, setCall] = useState<Call | null>(null);
  const [left, setLeft] = useState<{ because: string } | null>(null);
  const choosingScreen = useRef(false);
  const onChoosingScreen = useCallback((choosing: boolean) => {
    choosingScreen.current = choosing;
  }, []);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      const response = await fetch(`/api/join/${joinKey}`).catch(() => null);
      if (response?.ok) setInfo(await response.json());
      else if (response?.status === 404) setMissing(true);
      else timer = setTimeout(load, 2000);
    }
    void load();
    return () => clearTimeout(timer);
  }, [joinKey]);

  async function join() {
    setProblem("");
    const answer = await post<Call>(`/api/join/${joinKey}/token`, { consent: agreed });
    if ("error" in answer) setProblem(answer.error);
    else setCall(answer);
  }

  if (missing) {
    return (
      <main className="message">
        <h1>This link doesn&rsquo;t work</h1>
        <p>Ask the interviewer to send it again.</p>
      </main>
    );
  }
  if (!info) return <main className="message" aria-busy="true" />;
  if (left || info.ended) {
    return (
      <main className="message">
        <h1>
          {info.ended
            ? "This interview has ended"
            : left?.because
              ? "You\u2019re no longer in the call"
              : "You have left the interview"}
        </h1>
        <p>{(!info.ended && left?.because) || `Thank you, ${info.candidate}. You can close this page.`}</p>
        {!info.ended && (
          <button type="button" className="quiet" onClick={() => window.location.reload()}>
            Rejoin
          </button>
        )}
      </main>
    );
  }

  if (!call) {
    return (
      <main className="entry-room">
        <Preview onReady={setDevice} />
        <div>
          <h1>Your interview</h1>
          <p className="sub">
            {info.candidate}, {info.role}
          </p>
          <h2>What happens on this call</h2>
          <ul className="terms">
            <li>What you both say is written down as a transcript.</li>
            <li>
              Software checks the sound in your room, where you look, how your answers are worded and whether you
              leave this window, looking for signs of outside help. Short audio clips of those moments are kept.
            </li>
            <li>The interviewer sees the transcript and these checks during the call.</li>
            {info.sharedWithClaude && (
              <li>
                The text of some answers is sent to Claude, an AI model made by Anthropic, to check whether they
                sound read out.
              </li>
            )}
            <li>It can be wrong. The interviewer reviews each moment, and nothing is decided automatically.</li>
          </ul>
          <label className="agree">
            <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} />I agree to this
            for my interview
          </label>
          <button type="button" className="primary" disabled={!agreed || device !== ""} onClick={join}>
            Join the interview
          </button>
          {(device || problem) && (
            <p className="error" role="alert">
              {device || problem}
            </p>
          )}
          <p className="hint">Use headphones if you have them, and close other apps.</p>
        </div>
      </main>
    );
  }

  return (
    <LiveKitRoom
      className="room solo"
      serverUrl={call.url}
      token={call.token}
      connect
      audio
      video
      options={CALL_OPTIONS}
      onDisconnected={async (reason) => {
        const response = await fetch(`/api/join/${joinKey}`).catch(() => null);
        if (response?.ok) setInfo(await response.json());
        setLeft({ because: closedBecause(reason) });
      }}
    >
      <RoomAudioRenderer />
      <ClientReports choosingScreen={choosingScreen} />
      <Stage
        them="interviewer"
        themName="Interviewer"
        waiting={<p>The interviewer will join shortly.</p>}
        onChoosingScreen={onChoosingScreen}
      >
        <LeaveButton />
        <p className="reminder">Transcribed and checked for outside help</p>
      </Stage>
    </LiveKitRoom>
  );
}

function LeaveButton() {
  const room = useRoomContext();
  return (
    <button type="button" className="control leave" onClick={() => room.disconnect()}>
      <span>Leave</span>
    </button>
  );
}
