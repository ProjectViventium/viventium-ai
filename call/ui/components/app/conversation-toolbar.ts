'use client';

import { createContext } from 'react';

// The room owns the live controls. The persistent header supplies their host.
export const ConversationToolbar = createContext<HTMLElement | null>(null);
