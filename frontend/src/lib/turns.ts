// Which arrow a turn needs on the turn banner (components/trip/NavChip.tsx). A plain function, so it is tested with node --test.

import type { RouteStep } from './osrm.ts';

export type Glyph = 'straight' | 'slight' | 'turn' | 'sharp' | 'uturn' | 'arrive' | 'off';

/** Which arrow a step needs, and whether it turns left (the right-hand arrow, mirrored). */
export function glyphFor(step: (Pick<RouteStep, 'type' | 'modifier'> & { instruction?: string }) | null): { glyph: Glyph; left: boolean } {
  if (!step) return { glyph: 'straight', left: false };
  const text = (step.instruction ?? '').toLowerCase();
  if (step.type === 'arrive' || /^arrive/.test(text)) return { glyph: 'arrive', left: false };
  // Steps from the CrimeRadar API carry only the words ("Turn slight left onto Pine Street"): read the turn from them.
  const m = step.modifier
    ?? (/u-?turn/.test(text) ? 'uturn'
      : (/\b(slight|sharp)?\s*(left|right)\b/.exec(text)?.slice(1).filter(Boolean).join(' ') ?? ((/straight|continue|head /.test(text)) ? 'straight' : ''))) ;
  const left = m.includes('left');
  if (m === 'uturn') return { glyph: 'uturn', left: false };
  if (m.startsWith('slight')) return { glyph: 'slight', left };
  if (m.startsWith('sharp')) return { glyph: 'sharp', left };
  if (m === 'left' || m === 'right') return { glyph: 'turn', left };
  return { glyph: 'straight', left: false };
}

