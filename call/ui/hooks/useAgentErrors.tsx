import { useEffect, useRef } from 'react';
import { useAgent, useSessionContext } from '@livekit/components-react';
import { nativePair } from '@/lib/native-call';

// When her side of the room fails (a restart, or she could not answer), the room is closed; the page then says so in
// its own place and joins again by itself (components/app/app.tsx), so there is nothing to press and no toast to read.
// The library's own reason goes to the console for whoever debugs.
// Once per room, and only a start that failed counts (onFailed): she joined and then left (a restart, a settings change)
// is no failure of a start (onLeft), so the page rejoins without counting it. Before, one restart counted as two
// failures (the library says it twice), and with the first room after it missing her (LiveKit still offering it to the
// agent that had just stopped), the page gave up for good after a single settings change.
export function useAgentErrors({
  onFailed,
  onHere,
  onLeft,
}: { onFailed?: () => void; onHere?: () => void; onLeft?: () => void } = {}) {
  const agent = useAgent();
  const { isConnected, connectionState, end } = useSessionContext();
  const said = useRef(false); // (this room's end already reported)
  const joined = useRef(false); // (she was in this room)

  useEffect(() => {
    if (!isConnected) {
      said.current = false;
      joined.current = false;
    }
  }, [isConnected]);
  useEffect(() => {
    // A full LiveKit rejoin temporarily removes remote participants.
    // Let the SDK restore the room before concluding the agent is gone.
    if (nativePair() && connectionState !== 'connected') return;
    if (isConnected && agent.state === 'failed' && !said.current) {
      said.current = true;
      console.warn('conversation ended:', agent.failureReasons);
      if (joined.current) onLeft?.();
      else onFailed?.();
      end();
    }
  }, [agent, isConnected, connectionState, end, onFailed, onLeft]);
  useEffect(() => {
    if (isConnected && agent.isConnected) {
      joined.current = true;
      onHere?.(); // (she joined: a failure before this one is behind us)
    }
  }, [isConnected, agent.isConnected, onHere]);
}
