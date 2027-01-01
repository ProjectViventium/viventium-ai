import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useTheme } from 'next-themes';
import { Track } from 'livekit-client';
import { AnimatePresence, type MotionProps, motion } from 'motion/react';
import {
  type TrackReference,
  VideoTrack,
  useLocalParticipant,
  useTracks,
  useVoiceAssistant,
} from '@livekit/components-react';
import { Mark } from '@/components/app/mark';
import { Soulface, type usePresence } from '@/components/app/presence';
import { cn } from '@/lib/shadcn/utils';
import { soulBodyPreference } from '@/lib/soul-choice';
import { AudioVisualizer } from './audio-visualizer';

const ANIMATION_TRANSITION: MotionProps['transition'] = {
  type: 'spring',
  stiffness: 675,
  damping: 75,
  mass: 1,
};

const tileViewClassNames = {
  // GRID
  // 2 Columns x 3 Rows
  grid: [
    'h-full w-full',
    'grid gap-x-2 place-content-center',
    'grid-cols-[1fr_1fr] grid-rows-[100%_0_0]',
  ],
  // Agent
  // chatOpen: true,
  // hasSecondTile: true
  // layout: Column 1 / Row 1
  // align: x-end y-center
  agentChatOpenWithSecondTile: ['col-start-1 row-start-1', 'self-center justify-self-end'],
  // Agent
  // chatOpen: true,
  // hasSecondTile: false
  // layout: Column 1 / Row 1 / Column-Span 2
  // align: x-center y-center
  agentChatOpenWithoutSecondTile: ['col-start-1 row-start-1', 'col-span-2', 'place-content-center'],
  // Agent
  // chatOpen: false
  // layout: Column 1 / Row 1 / Column-Span 2 / Row-Span 3
  // align: x-center y-center
  agentChatClosed: ['col-start-1 row-start-1', 'col-span-2 row-span-3', 'place-content-center'],
  // Second tile
  // chatOpen: true,
  // hasSecondTile: true
  // layout: Column 2 / Row 1
  // align: x-start y-center
  secondTileChatOpen: ['col-start-2 row-start-1', 'self-center justify-self-start'],
  // Second tile
  // chatOpen: false,
  // hasSecondTile: false
  // layout: Column 2 / Row 2
  // align: x-end y-end
  secondTileChatClosed: ['col-start-2 row-start-3', 'place-content-end'],
};

export function useLocalTrackRef(source: Track.Source) {
  const { localParticipant } = useLocalParticipant();
  const publication = localParticipant.getTrackPublication(source);
  const trackRef = useMemo<TrackReference | undefined>(
    () => (publication ? { source, participant: localParticipant, publication } : undefined),
    [source, publication, localParticipant]
  );
  return trackRef;
}

interface TileLayoutProps {
  presence: ReturnType<typeof usePresence>;
  trialTheme?: string;
  joined: boolean;
  isChatOpen: boolean;
  /** The microphone is on: a call (Soulface listens and hushes by the call mode: Talk, Quiet, Listen). */
  talking?: boolean;
  mode?: string;
  audioVisualizerType?: 'bar' | 'wave' | 'grid' | 'radial';
  audioVisualizerColor?: `#${string}`;
  audioVisualizerColorShift?: number;
  audioVisualizerWaveLineWidth?: number;
  audioVisualizerGridRowCount?: number;
  audioVisualizerGridColumnCount?: number;
  audioVisualizerRadialBarCount?: number;
  audioVisualizerRadialRadius?: number;
  audioVisualizerBarCount?: number;
}

export function TileLayout({
  presence,
  trialTheme,
  joined,
  isChatOpen,
  talking = false,
  mode = 'talk',
  audioVisualizerType,
  audioVisualizerColor,
  audioVisualizerColorShift,
  audioVisualizerBarCount,
  audioVisualizerRadialBarCount,
  audioVisualizerRadialRadius,
  audioVisualizerGridRowCount,
  audioVisualizerGridColumnCount,
  audioVisualizerWaveLineWidth,
}: TileLayoutProps) {
  // Keep the session subscription on the persistent tile. Unmounting a second
  // useAgent inside the face resets LiveKit's shared join timeout during a call.
  const voice = useVoiceAssistant();
  const { videoTrack: agentVideoTrack } = voice;
  const [screenShareTrack] = useTracks([Track.Source.ScreenShare]);
  const cameraTrack: TrackReference | undefined = useLocalTrackRef(Track.Source.Camera);

  const isCameraEnabled = cameraTrack && !cameraTrack.publication.isMuted;
  const isScreenShareEnabled = screenShareTrack && !screenShareTrack.publication.isMuted;
  const hasSecondTile = isCameraEnabled || isScreenShareEnabled;

  const animationDelay = isChatOpen ? 0 : 0.15;
  const isAvatar = agentVideoTrack !== undefined;
  // Her presence: the dots, or Soulface when enabled (components/app/presence.tsx); the dots again
  // whenever Soulface cannot be shown here.
  const { resolvedTheme } = useTheme();
  const [soulfaceFailed, setSoulfaceFailed] = useState(false);
  // A new choice can recover from a missing asset or lost context. Routine
  // Feelings reads must not repeatedly retry WebGL on unsupported hardware.
  useEffect(() => {
    if (soulfaceFailed) return soulBodyPreference.subscribe(() => setSoulfaceFailed(false));
  }, [soulfaceFailed]);
  // One that stood and lost its drawing surface (macOS takes it back now and then) is drawn again a moment later, three tries
  // at most until it has stood for a minute. One that never stood here is tried once more: its file may have broken off.
  const tries = useRef<number>(undefined);
  const lostFace = (stood: number) => {
    if (stood > 60_000 || (stood && tries.current === undefined)) tries.current = 3;
    tries.current ??= 1;
    setSoulfaceFailed(true);
  };
  useEffect(() => {
    if (!soulfaceFailed || !tries.current) return;
    const again = window.setTimeout(
      () => {
        tries.current = (tries.current ?? 1) - 1;
        setSoulfaceFailed(false);
      },
      1000 * (4 - tries.current)
    );
    return () => window.clearTimeout(again);
  }, [soulfaceFailed]);
  useEffect(() => {
    if (presence.shown === 'dots') setSoulfaceFailed(false);
  }, [presence.shown]);
  const soulface = presence.shown === 'soulface' && !soulfaceFailed;
  const videoWidth = agentVideoTrack?.publication.dimensions?.width ?? 0;
  const videoHeight = agentVideoTrack?.publication.dimensions?.height ?? 0;

  return (
    <div className="vx-tile pointer-events-none">
      <div className="relative mx-auto h-full max-w-2xl">
        <div className={cn(tileViewClassNames.grid)}>
          {/* Agent */}
          <div
            className={cn([
              'grid',
              !isChatOpen && tileViewClassNames.agentChatClosed,
              isChatOpen && hasSecondTile && tileViewClassNames.agentChatOpenWithSecondTile,
              isChatOpen && !hasSecondTile && tileViewClassNames.agentChatOpenWithoutSecondTile,
            ])}
          >
            <AnimatePresence mode="popLayout">
              {!isAvatar && (
                // Audio Agent
                <motion.div
                  key="agent"
                  // The stage sizes one face directly. Projecting its old center
                  // into the new row clips the face when a message arrives.
                  layoutId={hasSecondTile ? 'agent' : undefined}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{
                    ...ANIMATION_TRANSITION,
                    delay: animationDelay,
                  }}
                  className={cn('relative aspect-square h-[90px]')}
                >
                  {soulface ? (
                    <Soulface
                      voice={voice}
                      joined={!!joined}
                      themeMode={(trialTheme ?? resolvedTheme) === 'light' ? 'light' : 'dark'}
                      talking={talking}
                      mode={mode}
                      bands={presence.bands}
                      onFailed={lostFace}
                      className="vx-soul absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2"
                    />
                  ) : !talking ? (
                    // (while typing, show Viventium's own mark. The dots show her voice during a call.)
                    <div className="vx-identity absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2">
                      <Mark size={156} />
                    </div>
                  ) : (
                    <AudioVisualizer
                      key="audio-visualizer"
                      initial={{ scale: 1 }}
                      animate={{ scale: isChatOpen ? 0.2 : 1 }}
                      transition={{
                        ...ANIMATION_TRANSITION,
                        delay: animationDelay,
                      }}
                      audioVisualizerType={audioVisualizerType}
                      audioVisualizerColor={audioVisualizerColor}
                      audioVisualizerColorShift={audioVisualizerColorShift}
                      audioVisualizerBarCount={audioVisualizerBarCount}
                      audioVisualizerRadialBarCount={audioVisualizerRadialBarCount}
                      audioVisualizerRadialRadius={audioVisualizerRadialRadius}
                      audioVisualizerGridRowCount={audioVisualizerGridRowCount}
                      audioVisualizerGridColumnCount={audioVisualizerGridColumnCount}
                      audioVisualizerWaveLineWidth={audioVisualizerWaveLineWidth}
                      isChatOpen={isChatOpen}
                      // The dots have their own row above the transcript, with no patch or shadow.
                      className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2"
                      style={{ color: audioVisualizerColor }}
                    />
                  )}
                </motion.div>
              )}

              {isAvatar && (
                // Avatar Agent
                <motion.div
                  key="avatar"
                  layoutId="avatar"
                  initial={{
                    scale: 1,
                    opacity: 1,
                    maskImage:
                      'radial-gradient(circle, rgba(0, 0, 0, 1) 0, rgba(0, 0, 0, 1) 20px, transparent 20px)',
                    filter: 'blur(20px)',
                  }}
                  animate={{
                    maskImage:
                      'radial-gradient(circle, rgba(0, 0, 0, 1) 0, rgba(0, 0, 0, 1) 500px, transparent 500px)',
                    filter: 'blur(0px)',
                    borderRadius: isChatOpen ? 6 : 12,
                  }}
                  transition={{
                    ...ANIMATION_TRANSITION,
                    delay: animationDelay,
                    maskImage: {
                      duration: 1,
                    },
                    filter: {
                      duration: 1,
                    },
                  }}
                  className={cn(
                    'overflow-hidden bg-black drop-shadow-xl/80',
                    isChatOpen ? 'h-[90px]' : 'h-auto w-full'
                  )}
                >
                  <VideoTrack
                    width={videoWidth}
                    height={videoHeight}
                    trackRef={agentVideoTrack}
                    className={cn(isChatOpen && 'size-[90px] object-cover')}
                  />
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          <div
            className={cn([
              'grid',
              isChatOpen && tileViewClassNames.secondTileChatOpen,
              !isChatOpen && tileViewClassNames.secondTileChatClosed,
            ])}
          >
            {/* Camera & Screen Share */}
            <AnimatePresence>
              {((cameraTrack && isCameraEnabled) || (screenShareTrack && isScreenShareEnabled)) && (
                <motion.div
                  key="camera"
                  layout="position"
                  layoutId="camera"
                  initial={{
                    opacity: 0,
                    scale: 0,
                  }}
                  animate={{
                    opacity: 1,
                    scale: 1,
                  }}
                  exit={{
                    opacity: 0,
                    scale: 0,
                  }}
                  transition={{
                    ...ANIMATION_TRANSITION,
                    delay: animationDelay,
                  }}
                  className="aspect-square size-[90px] drop-shadow-lg/20"
                >
                  <VideoTrack
                    trackRef={cameraTrack || screenShareTrack}
                    width={(cameraTrack || screenShareTrack)?.publication.dimensions?.width ?? 0}
                    height={(cameraTrack || screenShareTrack)?.publication.dimensions?.height ?? 0}
                    className="bg-muted aspect-square size-[90px] rounded-md object-cover"
                  />
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>
      </div>
    </div>
  );
}
