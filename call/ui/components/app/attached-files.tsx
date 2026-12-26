'use client';

import { useEffect, useMemo, useState } from 'react';
import { FileIcon, X } from 'lucide-react';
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
export type SentFile = File | { name: string; size: number; type: string };

const FileSign = ({ className }: { className?: string }) => (
  <FileIcon className={cn('text-muted-foreground size-4 shrink-0', className)} aria-hidden />
);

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
 * Files in a message: a small picture for a photo or a video, and each one's name and size. With `onRemove`, a draft's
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
      {files.map((file, index) => (
        <span
          key={`${file.name}-${file.size}-${index}`}
          className="bg-foreground/5 flex max-w-60 items-center gap-1.5 rounded-xl p-1 pr-2 text-xs"
        >
          {file instanceof File && PICTURE.test(file.type) ? (
            <Thumb file={file} />
          ) : (
            <FileSign className="ml-1" />
          )}
          <span className="min-w-0">
            <span className="block truncate" title={file.name}>
              {file.name}
            </span>
            <span className="text-muted-foreground block">{fileSize(file.size)}</span>
          </span>
          {onRemove && (
            <button
              type="button"
              aria-label={`Remove ${file.name}`}
              onClick={() => onRemove(index)}
              className="hover:bg-foreground/10 ml-auto shrink-0 rounded-full p-1"
            >
              <X className="size-3" />
            </button>
          )}
        </span>
      ))}
      {onClear && files.length > 1 && (
        <button
          type="button"
          onClick={onClear}
          className="text-muted-foreground hover:text-foreground px-1 text-xs"
        >
          Remove all
        </button>
      )}
    </div>
  );
}
