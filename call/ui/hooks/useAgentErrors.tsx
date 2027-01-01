import { useEffect, useRef } from 'react';
import { Track } from 'livekit-client';
import { useAgent, useSessionContext } from '@livekit/components-react';

// A full reconnect removes and restores participants. useAgent keeps the old departure
// until disconnect, even as the same room reports her new state and microphone.
export function useRoomAgent() {
  const agent = useAgent();
  if (agent.state !== 'failed') return agent;
  const participant = agent.internal.agentParticipant;
  const state = agent.attributes['lk.agent.state'];
  if (!participant || (state !== 'listening' && state !== 'thinking' && state !== 'speaking'))
    return agent;
  const publication = participant.getTrackPublication(Track.Source.Microphone);
  return {
    state,
    isConnected: true,
    identity: participant.identity,
    microphoneTrack: publication && { participant, publication },
  } as const;
}

// When her side of the room fails (a restart, or she could not answer), the room is closed; the page then says so in
// its own place and joins again by itself (components/app/app.tsx), so there is nothing to press and no toast to read.
// The library's own reason goes to the console for whoever debugs.
// Once per room, and only a start that failed counts (onFailed): she joined and then left (a restart, a settings change)
// is no failure of a start (onLeft), so the page rejoins without counting it. Before, one restart counted as two
// failures (the library says it twice), and with the first room after it missing her (LiveKit still offering it to the
// agent that had just stopped), the page gave up for good after a single settings change.
export const HER_START_MS = 240_000;

export function useAgentErrors({
  onFailed,
  onHere,
  onLeft,
  coming,
}: {
  onFailed?: () => void;
  onHere?: () => void;
  onLeft?: () => void;
  coming?: () => Promise<boolean | undefined>; // (whether she is on her way to this room, or in it; undefined: not known)
} = {}) {
  const agent = useRoomAgent();
  const { isConnected, connectionState, end } = useSessionContext();
  const connected = connectionState === 'connected';
  const said = useRef(false); // (this room's end already reported)
  const joined = useRef(false); // (she was in this room)

  useEffect(() => {
    if (!isConnected) {
      said.current = false;
      joined.current = false;
    }
  }, [isConnected]);
  useEffect(() => {
    if (connected && agent.state === 'failed' && !said.current) {
      said.current = true;
      console.warn('conversation ended:', agent.failureReasons);
      if (joined.current) onLeft?.();
      else onFailed?.();
      end();
    }
  }, [agent, connected, end, onFailed, onLeft]);
  // Her start has taken half a minute on a busy Mac. The page stays for as long as she is on her way (LiveKit's own limit
  // is HER_START_MS), so it is still there when she comes; with nobody on the way, said twice, it is a failed start, as
  // before. An answer that did not come is no answer: a busy Mac, or a phone just awake.
  const { isConnected: here } = agent;
  useEffect(() => {
    if (!connected || here || !coming) return;
    let timer = 0;
    let nobody = 0;
    const look = async () => {
      const her = await coming();
      if (timer < 0) return;
      nobody = her === false ? nobody + 1 : 0;
      if (nobody < 2 || said.current) {
        timer = window.setTimeout(look, 5_000);
        return;
      }
      said.current = true;
      onFailed?.();
      end();
    };
    timer = window.setTimeout(look, 15_000);
    return () => {
      window.clearTimeout(timer);
      timer = -1;
    };
  }, [connected, here, coming, onFailed, end]);
  useEffect(() => {
    if (isConnected && agent.isConnected) {
      joined.current = true;
      onHere?.(); // (she joined: a failure before this one is behind us)
    }
  }, [isConnected, agent.isConnected, onHere]);
}
