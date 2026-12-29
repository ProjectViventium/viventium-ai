'use client';

import { useEffect, useState } from 'react';
import { type VariantProps, cva } from 'class-variance-authority';
import { Track } from 'livekit-client';
import {
  type TrackReferenceOrPlaceholder,
  useMaybeRoomContext,
  useMediaDeviceSelect,
} from '@livekit/components-react';
import { AgentAudioVisualizerBar } from '@/components/agents-ui/agent-audio-visualizer-bar';
import { AgentTrackToggle } from '@/components/agents-ui/agent-track-toggle';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { type toggleVariants } from '@/components/ui/toggle';
import { cn } from '@/lib/shadcn/utils';
import { StartProblem } from '@/lib/start-call';

const selectVariants = cva(
  [
    'rounded-l-none shadow-none pl-2 ',
    'text-foreground hover:text-muted-foreground',
    'peer-data-[state=on]/track:bg-muted peer-data-[state=on]/track:hover:bg-foreground/10',
    'peer-data-[state=off]/track:text-destructive',
    'peer-data-[state=off]/track:focus-visible:border-destructive peer-data-[state=off]/track:focus-visible:ring-destructive/30',
    '[&_svg]:opacity-100',
  ],
  {
    variants: {
      variant: {
        default: [
          'border-none',
          'peer-data-[state=off]/track:bg-destructive/10',
          'peer-data-[state=off]/track:hover:bg-destructive/15',

          'dark:peer-data-[state=on]/track:bg-accent',
          'dark:peer-data-[state=on]/track:hover:bg-foreground/10',
          'dark:peer-data-[state=off]/track:bg-destructive/10',
          'dark:peer-data-[state=off]/track:hover:bg-destructive/15',
        ],
        outline: [
          'border border-l-0',
          'peer-data-[state=off]/track:border-destructive/20',
          'peer-data-[state=off]/track:bg-destructive/10',
          'peer-data-[state=off]/track:hover:bg-destructive/15',
          'peer-data-[state=on]/track:hover:border-foreground/12',

          'dark:peer-data-[state=off]/track:bg-destructive/10',
          'dark:peer-data-[state=off]/track:hover:bg-destructive/15',
          'dark:peer-data-[state=on]/track:bg-accent',
          'dark:peer-data-[state=on]/track:hover:bg-foreground/10',
        ],
      },
      size: {
        default: 'w-[180px]',
        sm: 'w-auto',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  }
);

/**
 * Props for the TrackDeviceSelect component. */
type TrackDeviceSelectProps = React.ComponentProps<typeof SelectTrigger> &
  VariantProps<typeof selectVariants> & {
    /**
     * The type of media device (audioinput or videoinput).
     */
    kind: MediaDeviceKind;
    /**
     * The size of the select.
     * @defaultValue 'default'
     */
    size?: 'default' | 'sm';
    /**
     * The variant of the select.
     * @defaultValue 'default'
     */
    variant?: 'default' | 'outline' | null;
    onMediaDeviceError?: (error: Error) => void;
    /**
     * Callback when the active device changes.
     */
    onActiveDeviceChange?: (deviceId: string) => void;
    /**
     * Callback when the list is opened or closed.
     */
    onOpenChange?: (open: boolean) => void;
  };

// The inputs by name, as last seen: a picker made anew has none until they are read, and its button would go and come back.
const named = new Map<MediaDeviceKind, MediaDeviceInfo[]>();
export function microphoneName(id?: string) {
  return named.get('audioinput')?.find((device) => device.deviceId === id)?.label;
}
function useInputs(kind: MediaDeviceKind, devices: MediaDeviceInfo[]) {
  const [unread] = useState(devices);
  const seen = named.get(kind) ?? [];
  if (devices === unread && !devices.length) return seen;
  let now = devices.filter((device) => device.deviceId && device.label);
  // (a list may come without names: what is in it by its id is there, and one without ids does not tell what is gone)
  if (!now.length)
    now = seen.filter(({ deviceId }) =>
      devices.some((device) => !device.deviceId || device.deviceId === deviceId)
    );
  named.set(kind, now);
  return now;
}

/**
 * A select component for selecting a media device.
 *
 * @extends ComponentProps<'button'>
 *
 * @example
 * ```tsx
 * <TrackDeviceSelect
 *   size="sm"
 *   variant="outline"
 *   kind="audioinput"
 *   onActiveDeviceChange={setActiveDeviceId}
 * />
 * ```
 */
function TrackDeviceSelect({
  kind,
  size = 'default',
  variant = 'default',
  className,
  onMediaDeviceError,
  onActiveDeviceChange,
  onOpenChange,
  ...props
}: TrackDeviceSelectProps) {
  const room = useMaybeRoomContext();
  // Enumeration must never acquire a second microphone. Capture belongs to the track toggle.
  const { devices, activeDeviceId, setActiveMediaDevice } = useMediaDeviceSelect({
    room,
    kind,
    requestPermissions: false,
    onError: onMediaDeviceError,
  });
  const choices = useInputs(kind, devices);
  const shown = choices.length > 1;
  // (a list that goes away while it is open, its inputs unplugged, is closed)
  useEffect(() => (shown ? () => onOpenChange?.(false) : undefined), [shown, onOpenChange]);
  if (!shown) return null;

  const select = async (id: string) => {
    const current = () => room?.localParticipant.getTrackPublication(Track.Source.Microphone);
    const publication = kind === 'audioinput' ? current() : undefined;
    const mic = publication?.audioTrack;
    const input = mic && !mic.isMuted ? mic.mediaStreamTrack : undefined;
    const previous = mic?.constraints.deviceId ?? activeDeviceId;
    try {
      await setActiveMediaDevice(id);
      onActiveDeviceChange?.(room?.getActiveDevice(kind) ?? id);
    } catch (error) {
      // LiveKit stops the old input before opening the new one. If opening fails, the
      // publication can still say it is on and the next unmute would retry the failed input.
      if (mic && input?.readyState === 'ended') {
        const stillOurs = () => {
          const target = mic.constraints.deviceId;
          return (
            current() === publication &&
            publication?.audioTrack === mic &&
            mic.mediaStreamTrack === input &&
            (target === id ||
              (typeof target === 'object' && 'exact' in target && target.exact === id))
          );
        };
        if (!stillOurs()) return;
        try {
          if (!mic.isMuted) await mic.mute();
          // While muted, setDeviceId only records the choice for the user's next unmute.
          if (!stillOurs()) return;
          if (mic.isMuted && previous) await mic.setDeviceId(previous);
        } catch (recoveryError) {
          if (!stillOurs()) return;
          onMediaDeviceError?.(
            new StartProblem(
              mic.isMuted
                ? 'The previous microphone could not be restored. Choose an input before turning it on.'
                : 'The microphone stopped. Turn it off, then choose another input.',
              { cause: { switchError: error, recoveryError } }
            )
          );
          return;
        }
      }
      if (error instanceof Error) onMediaDeviceError?.(error);
    }
  };

  return (
    <Select value={activeDeviceId} onValueChange={select} onOpenChange={onOpenChange}>
      <SelectTrigger
        aria-label={kind === 'audioinput' ? 'Microphone input' : 'Camera input'}
        className={cn(selectVariants({ size, variant }), className)}
        {...props}
      >
        {size !== 'sm' && <SelectValue className="text-sm" placeholder={`Select a ${kind}`} />}
      </SelectTrigger>
      <SelectContent position="popper">
        {choices.map((device) => (
          <SelectItem key={device.deviceId} value={device.deviceId} className="text-xs">
            {device.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/**
 * Props for the AgentTrackControl component.
 */
export type AgentTrackControlProps = VariantProps<typeof toggleVariants> & {
  /**
   * The type of media device (audioinput or videoinput).
   */
  kind: MediaDeviceKind;
  /**
   * The track source to control (Microphone, Camera, or ScreenShare).
   */
  source: 'camera' | 'microphone' | 'screen_share';
  /**
   * Whether the track is currently enabled/published.
   */
  pressed?: boolean;
  /**
   * Whether the control is in a pending/loading state.
   */
  pending?: boolean;
  /**
   * Whether the control is disabled.
   */
  disabled?: boolean;
  /**
   * The audio track reference for visualization (only for microphone).
   */
  audioTrack?: TrackReferenceOrPlaceholder;
  /**
   * Additional CSS class names to apply to the container.
   */
  className?: string;
  /**
   * Callback when the pressed state changes.
   */
  onPressedChange?: (pressed: boolean) => void;
  /**
   * Callback when a media device error occurs.
   */
  onMediaDeviceError?: (error: Error) => void;
  /**
   * Callback when the active device changes.
   */
  onActiveDeviceChange?: (deviceId: string) => void;
};

/**
 * A combined track toggle and device selector control.
 * Includes a toggle button and a dropdown to select the active device.
 * For microphone tracks, displays an audio visualizer.
 *
 * @example
 * ```tsx
 * <AgentTrackControl
 *   kind="audioinput"
 *   source={Track.Source.Microphone}
 *   pressed={isMicEnabled}
 *   audioTrack={micTrackRef}
 *   onPressedChange={(pressed) => setMicEnabled(pressed)}
 *   onActiveDeviceChange={(deviceId) => setMicDevice(deviceId)}
 * />
 * ```
 */
export function AgentTrackControl({
  kind,
  variant = 'default',
  source,
  pressed,
  pending,
  disabled,
  className,
  audioTrack,
  onPressedChange,
  onMediaDeviceError,
  onActiveDeviceChange,
}: AgentTrackControlProps) {
  // The published track stays live during enumeration. Keep Mute available.
  // Refresh the picker alone when capture starts or stops and labels can change: never while its list is open.
  const capture = pressed && !pending ? 'active' : 'idle';
  const [listOpen, setListOpen] = useState(false);
  const [labelsOf, setLabelsOf] = useState(capture);
  if (!listOpen && labelsOf !== capture) setLabelsOf(capture);
  return (
    <div
      className={cn(
        'flex items-center gap-0 rounded-md',
        variant === 'outline' && 'shadow-xs [&_button]:shadow-none',
        className
      )}
    >
      <AgentTrackToggle
        source={source}
        pending={pending}
        variant={variant ?? 'default'}
        pressed={pressed}
        disabled={disabled}
        onPressedChange={onPressedChange}
        className="peer/track group/track focus:z-10 has-[.audiovisualizer]:w-auto has-[.audiovisualizer]:px-3 has-[~_button]:rounded-r-none has-[~_button]:border-r-0 has-[~_button]:pr-2 has-[~_button]:pl-3"
      >
        {audioTrack && pressed && (
          <AgentAudioVisualizerBar
            size="icon"
            barCount={3}
            state={pressed ? 'speaking' : 'disconnected'}
            audioTrack={pressed ? audioTrack : undefined}
            className="audiovisualizer flex h-6 w-auto items-center justify-center gap-0.5"
          >
            <span
              className={cn([
                'h-full min-h-0.5 w-0.5 origin-center',
                'group-data-[state=on]/track:bg-foreground group-data-[state=off]/track:bg-destructive',
                'data-lk-muted:bg-muted',
              ])}
            />
          </AgentAudioVisualizerBar>
        )}
      </AgentTrackToggle>
      {kind && (
        <TrackDeviceSelect
          key={labelsOf} // (the devices have their names once one is open)
          onOpenChange={setListOpen}
          size="sm"
          kind={kind}
          variant={variant}
          onMediaDeviceError={onMediaDeviceError}
          onActiveDeviceChange={onActiveDeviceChange}
          className={cn([
            'relative',
            'before:bg-border before:absolute before:inset-y-0 before:left-0 before:my-2.5 before:w-px has-[~_button]:before:content-[""]',
            !pressed && 'before:bg-destructive/20',
          ])}
        />
      )}
    </div>
  );
}
