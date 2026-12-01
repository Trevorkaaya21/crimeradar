// "About the numbers": what the block score means, where the reports come from, and what they cannot show. The words come from
// GET /api/risk/meta (the data window, the share the city hides) so they are always the numbers the server uses.

import type { Lens, RiskMeta } from '../../api';
import { fmtDate } from '../../lib/format';

export default function AboutNumbers({ meta, lens }: { meta: RiskMeta | null; lens: Lens }) {
  const here = meta?.lenses.find((l) => l.key === lens);
  if (!meta || !here) return <p className="hint">Loading the labels from the server…</p>;
  const hidden = Math.round(here.redactedShare * 100);
  return (
    <>
      <ul className="note-list">
        <li><b>A low score means fewer reports, not that a place is safe.</b></li>
        <li>
          The score of a block (0 to 100) comes from the reports in the block and its 8 neighbors over {meta.history.years} years,
          shaped by the hour of the day. A block is elevated from the 75th percentile of block-hours and high from the 95th.
        </li>
        <li>
          Reports from {fmtDate(meta.history.from)} to {fmtDate(meta.history.to)}. The newest 14 days are still coming in, so they are left out.
        </li>
        {hidden >= 5 && (
          <li>The city hides the location of {hidden}% of these reports ({here.label.toLowerCase()}) to protect victims, so they are not on this map.</li>
        )}
        <li>Scores describe reported crime at a place and a time. Never use them to label a neighborhood or the people who live there.</li>
      </ul>
      <p className="hint">Model {meta.model}, data as of {fmtDate(meta.dataAsOf)}. Crime reports: Seattle Police Department open data.</p>
    </>
  );
}
