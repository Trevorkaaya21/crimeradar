// A short "More info" fold for small print that most people do not need: how a feed works, where data comes from, what a demo
// does, how a location is used. It stays closed until asked for, so each screen shows what to do first. Styles: styles/simple.css.

import type { ReactNode } from 'react';
import { Icon } from './ui';

export default function More({ label = 'More info', children }: { label?: string; children: ReactNode }) {
  return (
    <details className="more-info">
      <summary><Icon name="info" className="icon-sm" /><span>{label}</span><Icon name="chevron" className="icon-sm more-chev" /></summary>
      <div className="more-in">{children}</div>
    </details>
  );
}
