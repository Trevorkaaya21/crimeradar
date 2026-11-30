import { useEffect, useState } from 'react';

/**
 * An index that moves to the next item every `ms` milliseconds. It starts at a random item, so the
 * screen does not always open on the same line, and it stays still when the person prefers less motion.
 */
export function useRotating(count: number, ms: number): number {
  const [index, setIndex] = useState(() => Math.floor(Math.random() * Math.max(1, count)));
  useEffect(() => {
    if (count < 2 || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const id = window.setInterval(() => setIndex((n) => (n + 1) % count), ms);
    return () => window.clearInterval(id);
  }, [count, ms]);
  return index;
}
