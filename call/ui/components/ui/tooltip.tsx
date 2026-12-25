'use client';

import * as React from 'react';
import { Slot, Tooltip as TooltipPrimitive } from 'radix-ui';
import { cn } from '@/lib/shadcn/utils';

function TooltipProvider({
  delayDuration = 0,
  ...props
}: React.ComponentProps<typeof TooltipPrimitive.Provider>) {
  return (
    <TooltipPrimitive.Provider
      data-slot="tooltip-provider"
      delayDuration={delayDuration}
      {...props}
    />
  );
}

function Tooltip({ ...props }: React.ComponentProps<typeof TooltipPrimitive.Root>) {
  return <TooltipPrimitive.Root data-slot="tooltip" {...props} />;
}

function TooltipTrigger({ ...props }: React.ComponentProps<typeof TooltipPrimitive.Trigger>) {
  return <TooltipPrimitive.Trigger data-slot="tooltip-trigger" {...props} />;
}

function TooltipContent({
  className,
  sideOffset = 0,
  children,
  ...props
}: React.ComponentProps<typeof TooltipPrimitive.Content>) {
  return (
    <TooltipPrimitive.Portal>
      <TooltipPrimitive.Content
        data-slot="tooltip-content"
        sideOffset={sideOffset}
        className={cn(
          'bg-foreground text-background animate-in fade-in-0 zoom-in-95 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95 data-[side=bottom]:slide-in-from-top-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2 z-50 w-fit origin-(--radix-tooltip-content-transform-origin) rounded-md px-3 py-1.5 text-xs text-balance',
          className
        )}
        {...props}
      >
        {children}
        <TooltipPrimitive.Arrow className="bg-foreground fill-foreground z-50 size-2.5 translate-y-[calc(-50%_-_2px)] rotate-45 rounded-[2px]" />
      </TooltipPrimitive.Content>
    </TooltipPrimitive.Portal>
  );
}

/* What a button is, said at once where the pointer rests on it, and gone as it leaves or presses: the browser's own
   tip comes late, in macOS's grey. (Not on focus: a window that closes gives the focus back, and its tip would stay.) */
function Bare(props: React.ComponentProps<typeof Slot.Root>) {
  const own: Record<string, unknown> = { ...props }; // (a button's look hangs on its own state, never on the tip's)
  delete own['data-state'];
  delete own['data-slot'];
  return <Slot.Root {...own} />;
}
function Tip({ text, children }: { text?: string; children: React.ReactElement }) {
  if (!text) return children;
  return (
    <TooltipProvider delayDuration={80} skipDelayDuration={300} disableHoverableContent>
      <Tooltip>
        <TooltipTrigger asChild onFocus={(event) => event.preventDefault()}>
          <Bare>{children}</Bare>
        </TooltipTrigger>
        <TooltipContent sideOffset={7} collisionPadding={8} className="pointer-events-none">
          {text}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

export { Tip, Tooltip, TooltipTrigger, TooltipContent, TooltipProvider };
