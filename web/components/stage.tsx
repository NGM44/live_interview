"use client";

import {
  useConnectionState,
  useRemoteParticipants,
  useRoomContext,
  useTrackToggle,
  useTracks,
  VideoTrack,
} from "@livekit/components-react";
import { ConnectionState, DisconnectReason, Track } from "livekit-client";
import { type ReactNode, useEffect } from "react";
import type { Speaker } from "@/lib/types";
import { CameraIcon, MicIcon, ScreenIcon } from "./icons";

type ToggleSource = Track.Source.Microphone | Track.Source.Camera | Track.Source.ScreenShare;

function Toggle({
  source,
  icon,
  on,
  off,
  onPending,
}: {
  source: ToggleSource;
  icon: ReactNode;
  on: string;
  off: string;
  onPending?: (pending: boolean) => void;
}) {
  const { enabled, pending, toggle } = useTrackToggle({ source });
  useEffect(() => onPending?.(pending), [pending, onPending]);
  return (
    <button
      type="button"
      className="control"
      data-off={!enabled && source !== Track.Source.ScreenShare}
      aria-pressed={enabled}
      title={enabled ? on : off}
      disabled={pending}
      onClick={() => toggle()}
    >
      {icon}
      <span>{enabled ? on : off}</span>
    </button>
  );
}

/** Why the call closed, for the person it closed on. Empty if somebody ended it on purpose. */
export function closedBecause(reason?: DisconnectReason) {
  if (reason === DisconnectReason.CLIENT_INITIATED || reason === DisconnectReason.ROOM_DELETED) return "";
  if (reason === DisconnectReason.DUPLICATE_IDENTITY) return "You joined this call from another tab or device.";
  return "The connection was lost. Check your internet connection, then join again.";
}

/**
 * On an overloaded computer a camera can stay on and send no pictures, and the browser doesn't say so.
 * Starting it again brings the pictures back.
 */
function useWorkingCamera() {
  const room = useRoomContext();
  useEffect(() => {
    let pictures: number | undefined;
    let stuck = 0;
    const timer = setInterval(async () => {
      const camera = room.localParticipant.getTrackPublication(Track.Source.Camera)?.videoTrack;
      const on = camera && !camera.isMuted && !camera.isUpstreamPaused;
      const stats = on ? await camera.getRTCStatsReport() : undefined;
      const sent = [...(stats?.values() ?? [])].find((part) => part.type === "media-source")?.frames;
      stuck = sent !== undefined && sent === pictures ? stuck + 1 : 0;
      pictures = sent;
      if (stuck < 3) return;
      stuck = 0;
      await camera?.restartTrack().catch(() => {}); // Another app may be using it, so this tries again later.
    }, 2000);
    return () => clearInterval(timer);
  }, [room]);
}

/** The video area and call controls, shared by both sides of the call. */
export function Stage({
  them,
  themName,
  waiting,
  underVideo,
  onChoosingScreen,
  children,
}: {
  them: Speaker;
  themName: string;
  waiting: ReactNode;
  underVideo?: ReactNode;
  /** The browser's screen picker takes focus from the page, which isn't the same as leaving it. */
  onChoosingScreen?: (choosing: boolean) => void;
  children: ReactNode;
}) {
  useWorkingCamera();
  const connection = useConnectionState();
  const other = useRemoteParticipants().find((p) => p.identity === them);
  const tracks = useTracks([Track.Source.Camera, Track.Source.ScreenShare]);

  const find = (identity: string | undefined, source: Track.Source) =>
    tracks.find((t) => t.participant.identity === identity && t.source === source);
  const theirCamera = other && other.isCameraEnabled ? find(them, Track.Source.Camera) : undefined;
  const theirScreen = find(them, Track.Source.ScreenShare);
  const mine = tracks.find((t) => t.participant.isLocal && t.source === Track.Source.Camera);
  const main = theirScreen ?? theirCamera;

  return (
    <section className="stage" aria-label="Video call">
      <div className="screen">
        {main ? (
          <VideoTrack trackRef={main} className={theirScreen ? "fit" : "fill"} />
        ) : (
          <div className="waiting">{other ? <p>{themName}&rsquo;s camera is off.</p> : waiting}</div>
        )}

        {other && (
          <p className="nameplate">
            {themName}
            {!other.isMicrophoneEnabled && <span> (muted)</span>}
          </p>
        )}
        {(connection === ConnectionState.SignalReconnecting || connection === ConnectionState.Reconnecting) && (
          <p className="notice" role="status">
            Connection dropped. Reconnecting&hellip;
          </p>
        )}

        <div className="thumbs">
          {theirScreen && theirCamera && <VideoTrack trackRef={theirCamera} />}
          {mine && <VideoTrack trackRef={mine} className="mirror" />}
        </div>
      </div>

      {other && underVideo}

      <div className="controls">
        <Toggle source={Track.Source.Microphone} icon={<MicIcon />} on="Mute" off="Unmute" />
        <Toggle source={Track.Source.Camera} icon={<CameraIcon />} on="Stop camera" off="Start camera" />
        <Toggle
          source={Track.Source.ScreenShare}
          icon={<ScreenIcon />}
          on="Stop sharing"
          off="Share screen"
          onPending={onChoosingScreen}
        />
        {children}
      </div>
    </section>
  );
}
