import type { Alert, AlertsStatus } from '../../api';
import { formatDistance, formatTime, relativeTime, severityColor } from '../../lib/format';

interface SourceFreshness { name: string; ok: boolean; at: string | null; error: string | null }

/** One row per alert feed from GET /api/alerts/status. */
export function sourceFreshness(status: AlertsStatus | null): SourceFreshness[] {
  return (status?.sources ?? []).map((s) => ({ name: s.name, ok: !s.lastError, at: s.lastSuccessAt, error: s.lastError }));
}

export default function AlertCard({ alert, open }: { alert: Alert; open?: boolean }) {
  const color = severityColor(alert.severity);
  return (
    <article className={`alert-card${alert.demo ? ' demo' : ''}`} style={{ '--sev': color } as React.CSSProperties}>
      <header>
        <span className="sev">{alert.severity || 'Unknown'}</span>
        {alert.demo && <span className="demo-tag">DEMO</span>}
        <h3>{alert.event}</h3>
      </header>
      {alert.headline && <p className="headline">{alert.headline}</p>}
      <p className="meta">
        {alert.sender && <>{alert.sender} · </>}
        {alert.expires ? <>expires {formatTime(alert.expires)} ({relativeTime(alert.expires)})</> : alert.effective && <>issued {formatTime(alert.effective)}</>}
        {alert.magnitude != null && <> · M{alert.magnitude.toFixed(1)}</>}
        {alert.distanceKm != null && alert.distanceKm > 0 && <> · {formatDistance(alert.distanceKm * 1000)} away</>}
      </p>
      {alert.instruction && (
        <div className="instruction">
          <strong>Official instructions</strong>
          <p>{alert.instruction}</p>
        </div>
      )}
      {alert.description && (
        <details open={open}>
          <summary>Details{alert.areaDesc ? ` · ${alert.areaDesc}` : ''}</summary>
          <p className="desc">{alert.description}</p>
        </details>
      )}
      {alert.url && /^https?:/.test(alert.url) && (
        <a className="source" href={alert.url} target="_blank" rel="noreferrer">Read the official alert ↗</a>
      )}
    </article>
  );
}
