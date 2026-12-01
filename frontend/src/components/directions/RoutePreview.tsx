// Route preview, before you go: every turn of the chosen route with the level of the stretch it leads onto, the riskiest
// stretch called out first, and a tap on a turn shows it on the map.

import { useMemo, useState } from 'react';
import type { RouteOption } from '../../api';
import { useApp } from '../../context';
import { formatDistance } from '../../lib/format';
import { LEVEL_COLOR } from '../../lib/map/style';
import { previewSteps, riskiestStep, stretchTotals } from '../../lib/trip';
import { Icon, LEVEL_WORD } from '../ui';

export default function RoutePreview({ route, onClose }: { route: RouteOption; onClose: () => void }) {
  const { ctrl } = useApp();
  const steps = useMemo(() => previewSteps(route), [route]);
  const totals = useMemo(() => stretchTotals(route), [route]);
  const worst = riskiestStep(steps);
  const [focus, setFocus] = useState<number | null>(null);
  const show = (i: number) => { setFocus(i); ctrl.flyTo(steps[i].lat, steps[i].lng, 17); };

  return (
    <section className="route-preview" aria-label={`Preview of route ${route.id}`}>
      <div className="row-between">
        <h3>Preview of {route.id}</h3>
        <button className="icon-btn" type="button" aria-label="Close the preview" onClick={onClose}><Icon name="x" /></button>
      </div>
      <p className="rp-sum">
        {route.minutes} min · {formatDistance(route.distanceKm * 1000)} · {steps.length} step{steps.length === 1 ? '' : 's'}.{' '}
        {totals.high > 0 ? <><b>{formatDistance(totals.high)}</b> on high stretches{totals.elevated > 0 ? `, ${formatDistance(totals.elevated)} elevated` : ''}.</>
          : totals.elevated > 0 ? <>No high stretches; {formatDistance(totals.elevated)} elevated.</> : 'No high or elevated stretches.'}
      </p>
      {worst >= 0 && (
        <button type="button" className="rp-worst" onClick={() => show(worst)}>
          <Icon name="alert" className="icon-sm" />
          <span><b>Riskiest stretch:</b> step {worst + 1}, after “{steps[worst].instruction}”{steps[worst].highM > 0 ? ` (${formatDistance(steps[worst].highM)} high)` : ""}. Tap to see it on the map.</span>
        </button>
      )}
      <ol className="rp-steps" aria-label="Turns">
        {steps.map((s, i) => (
          <li key={i}>
            <button type="button" className={`rp-step${focus === i ? ' is-focus' : ''}`} onClick={() => show(i)}
              aria-label={`${s.instruction}${s.distanceM ? `, then ${formatDistance(s.distanceM)}` : ''}${s.level !== 'unknown' ? `, ${LEVEL_WORD[s.level].toLowerCase()} risk` : ''}. Show on the map`}>
              <span className="rp-dot" style={{ background: s.level === 'unknown' ? 'var(--text-3)' : LEVEL_COLOR[s.level] }} aria-hidden="true" />
              <span className="rp-what">{s.instruction}</span>
              <small>{s.distanceM ? formatDistance(s.distanceM) : ''}{s.level !== 'unknown' && s.level !== 'low' ? ` · ${LEVEL_WORD[s.level]}` : ''}</small>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}
