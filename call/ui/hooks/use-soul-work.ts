'use client';

import { useEffect, useState } from 'react';
import { usePathname } from 'next/navigation';
import { ConnectionState, type RemoteParticipant, type Room, RoomEvent } from 'livekit-client';
import { useSessionContext } from '@livekit/components-react';

// RoomActivity in call/agent.py publishes [distinct running Workers, oldest observation in ms].
const lifetime = 8000;

function sample(raw?: string) {
  if (!raw) return;
  try {
    const pair = JSON.parse(raw);
    if (!Array.isArray(pair) || pair.length !== 2 || !pair.every(Number.isSafeInteger)) return;
    const [count, at] = pair;
    const age = Date.now() - at;
    if (count > 0 && age >= 0 && age < lifetime) return { count, remaining: lifetime - age };
  } catch {
    // A missing or incompatible room signal is idle.
  }
}

function roomCue(room: Room, cue?: (name: string) => void) {
  // Cues are brief and never replayed. Only the current room's agent can send one.
  return function receive(
    data: Uint8Array,
    sender?: RemoteParticipant,
    _kind?: unknown,
    topic?: string
  ) {
    if (
      topic !== 'viv.soul' ||
      data.length > 192 ||
      !sender?.isAgent ||
      room.remoteParticipants.get(sender.identity) !== sender ||
      room.state !== ConnectionState.Connected ||
      document.hidden
    )
      return;
    cue?.(new TextDecoder().decode(data));
  };
}

// Only an open Work or Active panel needs these notifications. The face may be
// switched off or unavailable. Neither a frame nor a background timer is required.
const work = new Set(['work_changed', 'finished', 'success', 'failure', 'partial', 'cancelled']);
export function watchWork(room: Room, refresh: () => void) {
  const receive = roomCue(room, (name) => {
    if (work.has(name)) refresh();
  });
  room.on(RoomEvent.DataReceived, receive);
  room.on(RoomEvent.Reconnected, refresh);
  return () => {
    room.off(RoomEvent.DataReceived, receive);
    room.off(RoomEvent.Reconnected, refresh);
  };
}

export function useSoulWork(enabled: boolean, cue?: (event: string) => void): number {
  const { room, isConnected } = useSessionContext();
  const here = usePathname() === '/';
  const active = here && enabled && isConnected;
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!active) return;
    let expiry: number | undefined;
    let felt: string | undefined;
    // Her levels stay on her in the room. A page that opens later, or comes back, has them at once.
    function levels() {
      if (document.hidden || room.state !== ConnectionState.Connected) return;
      for (const participant of room.remoteParticipants.values()) {
        const now = participant.isAgent ? participant.attributes['viv.felt'] : undefined;
        // (Soulface switched off: they are taken back, and a page that still shows her is neutral again.)
        if (now !== undefined && now.length <= 192 && now !== felt) cue?.((felt = now) || '{}');
      }
    }
    function read() {
      window.clearTimeout(expiry);
      levels();
      if (!document.hidden && room.state === ConnectionState.Connected) {
        for (const participant of room.remoteParticipants.values()) {
          if (!participant.isAgent) continue;
          const work = sample(participant.attributes['viv.workers']);
          if (!work) continue;
          setCount(work.count);
          expiry = window.setTimeout(() => setCount(0), work.remaining);
          return;
        }
      }
      setCount(0);
    }
    const receive = roomCue(room, cue);
    function detach() {
      room.off(RoomEvent.DataReceived, receive);
      room.off(RoomEvent.ParticipantAttributesChanged, read);
      room.off(RoomEvent.ParticipantConnected, read);
      room.off(RoomEvent.ParticipantDisconnected, read);
      room.off(RoomEvent.ConnectionStateChanged, read);
      window.clearTimeout(expiry);
    }
    function visibility() {
      detach();
      if (!document.hidden) {
        room.on(RoomEvent.DataReceived, receive);
        room.on(RoomEvent.ParticipantAttributesChanged, read);
        room.on(RoomEvent.ParticipantConnected, read);
        room.on(RoomEvent.ParticipantDisconnected, read);
        room.on(RoomEvent.ConnectionStateChanged, read);
      }
      read();
    }
    visibility();
    document.addEventListener('visibilitychange', visibility);
    return () => {
      document.removeEventListener('visibilitychange', visibility);
      detach();
      setCount(0);
    };
  }, [active, room, cue]);
  return active ? count : 0;
}
