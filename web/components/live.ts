"use client";

import { useRoomContext } from "@livekit/components-react";
import { type RemoteParticipant, RoomEvent } from "livekit-client";
import { useEffect, useEffectEvent, useState } from "react";
import type { RecordEvent, SpeechEvent } from "@/lib/types";
import { byPlace } from "./record";

const reader = new TextDecoder();

/** Receives what the observer sends during the call, faster than the saved record can show it. */
export function useObserver<Message>(topic: string, onMessage: (message: Message) => void) {
  const room = useRoomContext();
  const receive = useEffectEvent(
    (data: Uint8Array, sender: RemoteParticipant | undefined, _kind: unknown, sentTopic?: string) => {
      // The observer is hidden, so it has no sender. Anything with one came from the candidate.
      if (sender === undefined && sentTopic === topic) onMessage(JSON.parse(reader.decode(data)));
    },
  );
  useEffect(() => {
    const listener = (...message: Parameters<typeof receive>) => receive(...message);
    room.on(RoomEvent.DataReceived, listener);
    return () => {
      room.off(RoomEvent.DataReceived, listener);
    };
  }, [room]);
}

/** The saved record, with what people are saying right now and what was only just noticed about it. */
export function useLiveRecord(saved: RecordEvent[]) {
  const [spoken, setSpoken] = useState<Record<string, SpeechEvent>>({});
  useObserver<SpeechEvent>("speech", (line) => setSpoken((known) => ({ ...known, [line.id]: line })));

  const events = [...saved];
  for (const line of Object.values(spoken)) {
    if (!line.text) continue; // It turned out to be somebody else, or only noise.
    const at = events.findIndex((event) => event.id === line.id);
    if (at === -1) events.push(line);
    else if (events[at].endMs <= line.endMs) events[at] = line;
  }
  return events.sort(byPlace);
}
