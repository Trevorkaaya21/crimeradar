// A fold: a card with a title and a one-line summary that opens to show the details. Folds keep a long panel short and easy to
// scan: the summary says the main thing, and a person opens only what they want. The screen decides which fold is open (one at a time).

import { useId, useRef, type ReactNode } from 'react';
import { Icon } from './ui';

interface Props {
  icon: string;
  title: string;
  /** The words (or the small picture) that say the main thing while the fold is shut. They stay on one line. */
  summary: ReactNode;
  open: boolean;
  onToggle: () => void;
  /** A small mark next to the title, for example "Needed". */
  flag?: string;
  /** The heading level of the title: 2 where the screen has an h1, 3 where it has its own h2. */
  level?: 2 | 3;
  children: ReactNode;
}

export default function Fold({ icon, title, summary, open, onToggle, flag, level = 2, children }: Props) {
  const id = useId();
  const box = useRef<HTMLElement>(null);
  const Heading = `h${level}` as 'h2' | 'h3';
  return (
    <section ref={box} className={`fold${open ? ' is-open' : ''}`}>
      <Heading className="fold-title">
        <button type="button" className="fold-head" id={`${id}-head`} aria-expanded={open} aria-controls={`${id}-body`} onClick={onToggle}>
          <span className="fold-ico" aria-hidden="true"><Icon name={icon} /></span>
          <span className="fold-text">
            <span className="fold-name">{title}{flag && <i className="fold-flag">{flag}</i>}</span>
            <span className="fold-sum">{summary}</span>
          </span>
          <span className="fold-chev" aria-hidden="true"><Icon name="chevron" /></span>
        </button>
      </Heading>
      {/* A shut fold is inert: nothing in it can be tabbed to or read while it is hidden. */}
      <div className="fold-body" id={`${id}-body`} role="region" aria-labelledby={`${id}-head`} inert={!open}
        onTransitionEnd={(e) => {
          // When a fold has finished opening, bring it into view (the panel scrolls a little, only if it must).
          if (open && e.target === e.currentTarget && e.propertyName === 'grid-template-rows') {
            const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            box.current?.scrollIntoView({ block: 'nearest', behavior: calm ? 'auto' : 'smooth' });
          }
        }}>
        <div className="fold-in"><div className="fold-pad">{children}</div></div>
      </div>
    </section>
  );
}
