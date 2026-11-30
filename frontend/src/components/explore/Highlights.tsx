// Highlights: a row of cards you swipe. Each card says one thing that the numbers show right now, in a plain sentence with a tiny picture,
// and a tap does something (shows that time, that crime or that area). The sentences are made in lib/insights.ts.

import { useEffect, useRef, useState, type CSSProperties } from 'react';
import type { Insight } from '../../lib/insights';
import { BAND_ICON, Icon, LevelBadge } from '../ui';

const LEVEL_WORD = { low: 'Lower', elevated: 'Elevated', high: 'High' } as const;

function Picture({ v }: { v: NonNullable<Insight['visual']> }) {
  if (v.kind === 'meters') {
    return (
      <span className="hl-meters" aria-hidden="true">
        {v.rows.map((r) => (
          <span key={r.label} className={`hl-meter${r.on ? ' is-on' : ''}`}>
            <span className="hl-meter-label">{r.label}</span>
            <span className="hl-meter-track"><i style={{ '--v': r.value } as CSSProperties} /></span>
          </span>
        ))}
      </span>
    );
  }
  return <span className="hl-level"><LevelBadge level={v.level} text={LEVEL_WORD[v.level]} /></span>;
}

interface Props {
  insights: Insight[];
  /** A tap on a card. */
  onAct: (insight: Insight) => void;
}

export default function Highlights({ insights, onAct }: Props) {
  const track = useRef<HTMLDivElement>(null);
  const [edge, setEdge] = useState({ start: true, end: false });
  const sync = () => {
    const t = track.current;
    if (t) setEdge({ start: t.scrollLeft < 4, end: t.scrollLeft + t.clientWidth >= t.scrollWidth - 4 });
  };
  useEffect(sync, [insights.length]);
  // An arrow goes to the next card. The cards snap into place when a finger swipes; for the arrow the snap is switched off while the
  // row glides (a glide inside a snapping row can stop half way in some browsers), and on again when it has arrived.
  const step = (dir: 1 | -1) => {
    const t = track.current;
    if (!t) return;
    const cards = t.querySelectorAll<HTMLElement>('.hl-card');
    if (cards.length < 2) return;
    const width = cards[1].offsetLeft - cards[0].offsetLeft;
    const to = Math.min(Math.max(0, Math.round(t.scrollLeft / width) + dir), cards.length - 1) * width;
    const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    t.style.scrollSnapType = 'none';
    t.scrollTo({ left: Math.min(to, t.scrollWidth - t.clientWidth), behavior: calm ? 'auto' : 'smooth' });
    window.setTimeout(() => { t.style.scrollSnapType = ''; }, calm ? 50 : 600);
  };
  if (!insights.length) return null;

  const iconOf = (i: Insight) => (i.icon.kind === 'band' ? BAND_ICON[String(i.icon.band)] : i.icon.name);

  return (
    <section className="hl" aria-label="Highlights">
      <div className="section-title">
        <span>Highlights</span>
        <span className="hl-nav">
          <button type="button" className="hl-btn is-prev" aria-label="Earlier highlight" disabled={edge.start} onClick={() => step(-1)}><Icon name="chevron" /></button>
          <button type="button" className="hl-btn is-next" aria-label="Next highlight" disabled={edge.end} onClick={() => step(1)}><Icon name="chevron" /></button>
        </span>
      </div>
      <div className="hl-track" ref={track} onScroll={sync}>
        {insights.map((i) => {
          return (
            <button key={i.id} type="button" className="hl-card" data-band={i.icon.kind === 'band' ? i.icon.band : undefined} onClick={() => onAct(i)}>
              <span className="hl-top">
                <span className="hl-ico" aria-hidden="true"><Icon name={iconOf(i)} /></span>
                <span className="hl-heads">
                  <span className="hl-kick">{i.kicker}</span>
                  <b className="hl-title">{i.title}</b>
                </span>
              </span>
              <span className="hl-body">{i.body}</span>
              {i.visual && <Picture v={i.visual} />}
              <span className="hl-hint">{i.hint}<Icon name="chevron" className="icon-sm" /></span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
