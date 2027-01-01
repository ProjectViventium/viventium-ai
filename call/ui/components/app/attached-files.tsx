'use client';

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { FileIcon, Play, X } from 'lucide-react';
import { isGif } from '@/lib/outbox';
import { cn } from '@/lib/shadcn/utils';

/** The chat's file limit, both ways (core/attachments.py MAX_BYTES). */
export const MAX_FILE_BYTES = 49_000_000;

export function fileSize(bytes: number): string {
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  if (bytes >= 1e3) return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
  return `${bytes} bytes`;
}

// A picture shown as a small picture; never an SVG (an image tag would not run its scripts, but nothing here needs one).
// An iPhone's photos and a video are drawn by some browsers only: each is tried.
const PICTURE = /^(image\/(png|jpe?g|gif|webp|bmp|avif|hei[cf])$|video\/)/;

/** A file in a message: the file itself (sent now), or what the conversation's record keeps of one sent earlier. */
export type SentFile = { name: string; size: number; type: string; gif?: string; photo?: string };

const FileSign = ({ className }: { className?: string }) => (
  <FileIcon className={cn('text-muted-foreground size-4 shrink-0', className)} aria-hidden />
);

// A new URL restarts the animation, including any black opening frames. Let
// the draft take the same image before the picker's effect releases it.
const images = new WeakMap<Blob, { url: string; users: number }>();
export function viewGif(blob: Blob) {
  const view = images.get(blob) ?? { url: URL.createObjectURL(blob), users: 0 };
  images.set(blob, view);
  view.users++;
  return {
    url: view.url,
    release() {
      if (--view.users) return;
      images.delete(blob);
      URL.revokeObjectURL(view.url);
    },
  };
}

// Keep the readable title for assistive technology. Export still carries the source ID.
export const gifTitles = new WeakMap<SentFile, string>();

export function useGifMotion(gif = true) {
  const [animates, setAnimates] = useState(false);
  useEffect(() => {
    if (!gif) return;
    const pref = window.matchMedia('(prefers-reduced-motion: reduce)');
    const changed = () => setAnimates(!pref.matches);
    changed();
    pref.addEventListener('change', changed);
    return () => pref.removeEventListener('change', changed);
  }, [gif]);
  return [animates, setAnimates] as const;
}

// Share one small readback surface across a picker. Never keep pictures across searches.
export function posterSampler() {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 32;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  if (!ctx) return null;
  ctx.imageSmoothingQuality = 'high';
  ctx.globalCompositeOperation = 'copy';
  return (frame: CanvasImageSource) => {
    ctx.drawImage(frame, 0, 0, 32, 32);
    return ctx.getImageData(0, 0, 32, 32).data;
  };
}

// Draw the same still in the picker, draft and paused message. A fade can start on
// solid black. Decode a later frame from the existing file only in that case.
export async function drawPoster(
  target: HTMLCanvasElement,
  src: string | HTMLImageElement,
  bytes?: Blob,
  sample = bytes && posterSampler()
) {
  const img = typeof src === 'string' ? new Image() : src;
  if (typeof src === 'string') {
    img.src = src;
    await img.decode();
  }
  if (!target.isConnected) return;
  const scale = Math.min(1, 576 / Math.max(img.naturalWidth, img.naturalHeight));
  target.width = Math.max(1, Math.round(img.naturalWidth * scale));
  target.height = Math.max(1, Math.round(img.naturalHeight * scale));
  const ctx = target.getContext('2d');
  if (!ctx) throw new Error('Preview unavailable');
  ctx.drawImage(img, 0, 0, target.width, target.height);
  if (!bytes || !sample) return;
  let pixels;
  try {
    pixels = sample(target);
  } catch {
    return; // Privacy controls can restrict canvas reads. Leave the image in place.
  }
  // (compressed, an even frame is a few levels apart from one place to the next, and still one dark tile to the eye)
  const empty = (data: Uint8ClampedArray) => data.every((v, i) => Math.abs(v - data[i % 4]) <= 8);
  if (!empty(pixels)) return { pixels, blank: false };
  const blank = { pixels, blank: true };
  if (
    typeof ImageDecoder === 'undefined' ||
    bytes.size > 12_000_000 ||
    img.naturalWidth * img.naturalHeight > 2_000_000
  )
    return blank;
  let decoder: ImageDecoder | undefined;
  let image: VideoFrame | undefined;
  try {
    decoder = new ImageDecoder({ data: bytes.stream(), type: bytes.type });
    await decoder.completed;
    const count = decoder.tracks.selectedTrack?.frameCount;
    if (!count || count < 2 || !target.isConnected) return blank;
    // Cap the work needed for animations with long chains of partial frames.
    image = (await decoder.decode({ frameIndex: Math.min(24, Math.floor(count / 2)) })).image;
    if (!target.isConnected || empty(sample(image))) return blank;
    ctx.globalCompositeOperation = 'copy';
    ctx.drawImage(image, 0, 0, target.width, target.height);
    return { pixels, blank: false };
  } catch {
    return blank;
  } finally {
    image?.close();
    decoder?.close();
  }
}

type GifFrame = {
  src: string;
  bytes?: Blob;
  className?: string;
  shown?: React.RefObject<HTMLImageElement | null>;
  onSize?: (width: number, height: number) => void;
  onError?: (src: string) => void;
  onBlank?: (src: string) => void;
};

export function GifPoster({ src, bytes, className, shown, onSize, onError, onBlank }: GifFrame) {
  const frame = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const target = frame.current!;
    // On pause paint from the decoded picture before the first still frame.
    const img = shown?.current;
    if (shown) shown.current = null;
    const source =
      img && img.getAttribute('src') === src && img.complete && img.naturalWidth ? img : src;
    void drawPoster(target, source, bytes)
      .then((poster) => {
        if (!target.isConnected) return;
        onSize?.(target.width, target.height);
        if (!poster?.blank || !onBlank) return;
        target.style.visibility = 'hidden';
        onBlank(src);
      })
      .catch(() => {
        if (target.isConnected) onError?.(src);
      });
  }, [src, bytes, shown, onSize, onError, onBlank]);
  return <canvas key={src} ref={frame} className={className} aria-hidden />;
}

function GifImage({ animates, ...frame }: GifFrame & { animates: boolean }) {
  const shown = useRef<HTMLImageElement | null>(null);
  if (!animates) return <GifPoster {...frame} shown={shown} />;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={frame.src}
      className={frame.className}
      draggable={false}
      alt=""
      onLoad={({ currentTarget: img }) => {
        shown.current = img;
        frame.onSize?.(img.naturalWidth, img.naturalHeight);
      }}
      onError={() => frame.onError?.(frame.src)}
    />
  );
}

/** A sent reaction and an offered GIF use the same still frame and playback control. */
export function GifButton({
  src,
  bytes,
  title,
  motion: [animates, setAnimates],
  onError,
}: GifFrame & { title?: string; motion: ReturnType<typeof useGifMotion> }) {
  const [lost, setLost] = useState('');
  const [frame, setFrame] = useState<{ src: string; width: number; height: number }>();
  const fit = frame?.src === src ? frame : undefined;
  // Size the button before either child can leave. Waiting for the tap lets
  // the browser clamp the scroll position while it swaps the two pictures.
  const onSize = useCallback(
    (width: number, height: number) => {
      if (width && height) setFrame((old) => (old?.src === src ? old : { src, width, height }));
    },
    [src]
  );
  if (lost === src)
    return (
      <span role="status" className="pr-11">
        {title ? `${title} (preview unavailable)` : 'Preview unavailable'}
      </span>
    );
  return (
    <button
      type="button"
      className="min-w-0"
      aria-label={[animates ? 'Stop GIF' : 'Play GIF', title].filter(Boolean).join(' ')}
      data-framed={fit && ''}
      style={
        fit && {
          width: `min(${fit.width}px, var(--photo-height) * ${fit.width / fit.height})`,
          aspectRatio: `${fit.width} / ${fit.height}`,
        }
      }
      onClick={() => setAnimates(!animates)}
    >
      <GifImage
        src={src}
        bytes={bytes}
        animates={animates}
        onSize={onSize}
        onError={onError ?? setLost}
      />
      {!animates && <Play aria-hidden />}
    </button>
  );
}

function GifPreview({ file }: { file: SentFile }) {
  const [animates, setAnimates] = useGifMotion();
  const [blank, setBlank] = useState('');
  const [preview, setPreview] = useState<{ file: File; url: string }>();
  const [lost, setLost] = useState('');
  useLayoutEffect(() => {
    if (!(file instanceof File)) return;
    const { url, release } = viewGif(file);
    setPreview({ file, url });
    return release;
  }, [file]);
  const url = preview?.file === file ? preview.url : undefined;
  // Older rows and rejected members of a group may have metadata alone.
  if (!(file instanceof File) || lost === url)
    return (
      <span role="status" className="py-4 pr-11 pl-3 text-xs">
        {file.name} (GIF preview unavailable)
      </span>
    );
  return (
    <span className="relative block">
      <span
        role="img"
        aria-label={gifTitles.get(file) ?? file.name}
        className="block min-h-[min(16dvh,7.5rem)] min-w-16"
      >
        {url && (
          <GifImage
            src={url}
            bytes={file}
            onBlank={setBlank}
            animates={animates}
            onError={setLost}
            className="block h-[min(16dvh,7.5rem)] max-w-[min(60vw,14rem)] min-w-16 rounded-2xl object-contain"
          />
        )}
      </span>
      {blank === url && (
        <button
          type="button"
          aria-label={animates ? 'Stop GIF' : 'Play GIF'}
          className={cn(
            'absolute inset-0 grid place-items-center rounded-2xl',
            !animates && 'bg-foreground/5'
          )}
          onClick={() => setAnimates(!animates)}
        >
          {!animates && (
            <span className="flex items-center gap-1 text-xs font-medium">
              <Play aria-hidden className="size-4 fill-current" /> GIF
            </span>
          )}
        </button>
      )}
    </span>
  );
}

// Its place is there at once, with the paper in it, and keeps its size: the picture comes into it once it can be drawn
// whole. The paper stays where there is none.
function Thumb({ file }: { file: File }) {
  const url = useMemo(() => URL.createObjectURL(file), [file]);
  const [drawn, setDrawn] = useState('');
  const [lost, setLost] = useState(''); // (the file is no picture after all)
  useEffect(() => () => URL.revokeObjectURL(url), [url]);
  const either = {
    src: url,
    className: cn('absolute inset-0 size-full object-cover', drawn !== url && 'opacity-0'),
    onError: () => setLost(url),
  };
  return (
    <span className="relative grid size-16 shrink-0 place-items-center overflow-hidden rounded-md">
      {drawn !== url && <FileSign />}
      {lost === url ? null : file.type.startsWith('video/') ? (
        // Its first frame; it does not play here. (One of which a browser has only the sound has no width.)
        <video
          {...either}
          aria-label={file.name}
          muted
          playsInline
          preload="auto"
          onLoadedData={({ currentTarget }) =>
            currentTarget.videoWidth ? setDrawn(url) : setLost(url)
          }
        />
      ) : (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          {...either}
          alt={file.name}
          onLoad={async ({ currentTarget }) => {
            await currentTarget.decode().catch(() => undefined);
            setDrawn(url);
          }}
        />
      )}
    </span>
  );
}

/**
 * GIFs stand alone. Other files keep their name and size. With `onRemove`, a draft's
 * files, each with its own remove button and one to remove them all.
 */
export function AttachedFiles({
  files,
  onRemove,
  onClear,
  className,
}: {
  files: SentFile[];
  onRemove?: (index: number) => void;
  onClear?: () => void;
  className?: string;
}) {
  if (!files.length) return null;
  return (
    <div
      className={cn('flex flex-wrap items-center gap-1.5', className)}
      aria-label={onRemove ? 'Files to send' : 'Files sent'}
    >
      {files.map((file, index) => {
        const gif = isGif(file);
        return (
          <span
            key={`${file.name}-${file.size}-${index}`}
            className={
              gif
                ? 'flex max-w-full items-start'
                : 'bg-foreground/5 flex max-w-60 items-center gap-1.5 rounded-xl p-1 pr-2 text-xs max-sm:max-w-full'
            }
          >
            {gif ? (
              <GifPreview file={file} />
            ) : file instanceof File && PICTURE.test(file.type) ? (
              <Thumb file={file} />
            ) : (
              <FileSign className="ml-1" />
            )}
            {!gif && (
              <span className="min-w-0">
                {/* (on a phone the whole name: files often differ only in its last words) */}
                <span
                  className="block truncate max-sm:wrap-anywhere max-sm:whitespace-normal"
                  title={file.name}
                >
                  {file.name}
                </span>
                {!(file instanceof File && PICTURE.test(file.type)) && (
                  <span className="text-muted-foreground block">{fileSize(file.size)}</span>
                )}
              </span>
            )}
            {onRemove && (
              <button
                type="button"
                aria-label={`Remove ${gifTitles.get(file) ?? file.name}`}
                aria-description={
                  files.length > 1 ? `Attachment ${index + 1} of ${files.length}` : undefined
                }
                onClick={() => onRemove(index)}
                className={cn(
                  'grid size-11 shrink-0 place-items-center rounded-full',
                  gif ? 'group' : 'hover:bg-foreground/10 ml-auto'
                )}
              >
                <X
                  aria-hidden
                  className={
                    gif
                      ? 'bg-foreground/10 text-muted-foreground group-hover:text-foreground size-6 rounded-full p-1'
                      : 'size-4'
                  }
                />
              </button>
            )}
          </span>
        );
      })}
      {onClear && files.length > 1 && (
        <button
          type="button"
          onClick={onClear}
          className="text-muted-foreground hover:text-foreground min-h-11 px-2 text-xs"
        >
          Remove all
        </button>
      )}
    </div>
  );
}
