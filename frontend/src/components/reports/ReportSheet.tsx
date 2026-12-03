// Report a crime that just happened: what kind, where (your location or a tap on the map), an optional photo,
// whether others should avoid the spot, and what happened in your own words. Every CrimeRadar user sees it for
// 24 hours, marked unverified. In danger? Call 911 first: this does not reach the police.

import { useEffect, useRef, useState, type FormEvent } from 'react';
import type { NewReport, ReportType } from '../../api';
import { useApp } from '../../context';
import { inSeattle, type LatLng } from '../../lib/geo';
import { useReturnFocus } from '../../lib/layerStore';
import { REPORT_TYPES, shrinkPhoto } from '../../lib/reports';
import { Floating, Icon } from '../ui';

interface Props {
  open: boolean;
  onClose: () => void;
  /** The signed-in name, shown on the report unless changed. */
  name: string;
  onSubmit: (body: NewReport) => Promise<{ localOnly?: boolean }>;
  /** A map pick is in progress (the form hides while you tap the map, and comes back when it ends). */
  pickActive: boolean;
}

const STORY_MAX = 2000;

export default function ReportSheet({ open, onClose, name, onSubmit, pickActive }: Props) {
  const { location, locate, startPick, toast, ctrl } = useApp();
  const [type, setType] = useState<ReportType | null>(null);
  const [where, setWhere] = useState<(LatLng & { label: string }) | null>(null);
  const [place, setPlace] = useState('');
  const [avoid, setAvoid] = useState(false);
  const [story, setStory] = useState('');
  const [shownAs, setShownAs] = useState(name);
  const [photo, setPhoto] = useState<string | null>(null);
  const [busy, setBusy] = useState<'photo' | 'locating' | 'sending' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const pickSeen = useRef(false);
  useReturnFocus(open);

  // Back to the form when the pick ends, also when it was cancelled.
  useEffect(() => {
    if (!picking) { pickSeen.current = false; return; }
    if (pickActive) pickSeen.current = true;
    else if (pickSeen.current) setPicking(false);
  }, [picking, pickActive]);

  // A fresh form each time it opens, starting at your location when it is set.
  useEffect(() => {
    if (!open) return;
    setType(null); setPlace(''); setAvoid(false); setStory(''); setPhoto(null); setError(null); setShownAs(name);
    setWhere(location ? { lat: location.lat, lng: location.lng, label: 'Your location' } : null);
    window.setTimeout(() => first.current?.focus(), 30);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open || picking) return null;

  const chooseType = (t: ReportType) => {
    setType(t);
    setAvoid(REPORT_TYPES.find((x) => x.key === t)?.avoidByDefault ?? false);
  };
  const useMine = async () => {
    setBusy('locating');
    setError(null);
    try {
      const l = await locate();
      setWhere({ lat: l.lat, lng: l.lng, label: 'Your location' });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not get your location. Pick the place on the map instead.');
    } finally { setBusy(null); }
  };
  const pick = () => {
    setPicking(true);
    startPick('Tap the map where it happened', (p) => {
      setWhere({ lat: p.lat, lng: p.lng, label: 'Point on the map' });
      setPicking(false);
    });
  };
  const onPhoto = async (file: File | undefined) => {
    if (!file) return;
    setBusy('photo');
    setError(null);
    try { setPhoto(await shrinkPhoto(file)); } catch (e) { setError(e instanceof Error ? e.message : 'This photo could not be used.'); } finally {
      setBusy(null);
      if (fileInput.current) fileInput.current.value = '';
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!type) { setError('Choose what kind of crime happened.'); return; }
    if (!where) { setError('Set where it happened: your location or a tap on the map.'); return; }
    if (!inSeattle(where.lat, where.lng)) { setError('CrimeRadar covers Seattle only: the place must be inside the city.'); return; }
    setBusy('sending');
    setError(null);
    try {
      const r = await onSubmit({ type, lat: where.lat, lng: where.lng, place: place.trim() || undefined, story: story.trim(), avoid, reporter: shownAs.trim() || undefined, photo });
      onClose();
      ctrl.flyTo(where.lat, where.lng, 15.5);
      toast(r.localOnly
        ? 'Saved on this device only: the reports server could not be reached. Other users will not see it yet.'
        : 'Reported. Every CrimeRadar user can see it for the next 24 hours.', { duration: 6000 });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send the report. Try again.');
    } finally { setBusy(null); }
  };

  return (
    <Floating>
      <div className="ez-overlay" onPointerDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
        <form className="ez-sheet report-sheet" role="dialog" aria-modal="true" aria-labelledby="report-title" onSubmit={submit} noValidate>
          <div className="report-head">
            <h2 id="report-title">Report a crime</h2>
            <button className="icon-btn" type="button" aria-label="Close" onClick={onClose}><Icon name="x" /></button>
          </div>
          <p className="report-911"><Icon name="phone" className="icon-sm" /><span>In danger or someone hurt? <a href="tel:911">Call 911</a> first. This report warns other CrimeRadar users; it does not reach the police.</span></p>

          <fieldset className="report-field">
            <legend>What happened?</legend>
            <div className="report-types" role="radiogroup" aria-label="Kind of crime">
              {REPORT_TYPES.map((t, i) => (
                <label key={t.key} className="report-type">
                  <input ref={i === 0 ? first : undefined} type="radio" name="report-type" id={`report-type-${t.key}`} checked={type === t.key} onChange={() => chooseType(t.key)} />
                  <span>{t.label}</span>
                </label>
              ))}
            </div>
          </fieldset>

          <fieldset className="report-field">
            <legend>Where?</legend>
            <div className="report-where">
              <span className={where ? 'report-where-set' : 'report-where-none'}>
                <Icon name="pin" className="icon-sm" />{where ? `${where.label} · ${where.lat.toFixed(4)}, ${where.lng.toFixed(4)}` : 'Not set yet'}
              </span>
              <div className="btn-row">
                <button className="btn btn-secondary btn-sm" type="button" disabled={busy === 'locating'} onClick={() => void useMine()}><Icon name="locate" className="icon-sm" />{busy === 'locating' ? 'Finding…' : 'My location'}</button>
                <button className="btn btn-secondary btn-sm" type="button" onClick={pick}><Icon name="crosshair" className="icon-sm" />Pick on map</button>
              </div>
            </div>
            <label className="field">
              <span>Street, corner or landmark (optional)</span>
              <input className="input" id="report-place" maxLength={120} placeholder="For example: 3rd Ave & Pine St" value={place} onChange={(e) => setPlace(e.target.value)} />
            </label>
          </fieldset>

          <div className="report-field switch-row">
            <div><b>Others should avoid this spot</b><p className="hint" style={{ margin: '2px 0 0' }}>Routes planned in the next hours go around it when they can.</p></div>
            <label className="toggle"><input type="checkbox" id="report-avoid" checked={avoid} aria-label="Others should avoid this spot" onChange={(e) => setAvoid(e.target.checked)} /><span /></label>
          </div>

          <label className="field report-field">
            <span>What happened, in your words</span>
            <textarea className="input report-story" id="report-story" rows={5} maxLength={STORY_MAX} value={story} onChange={(e) => setStory(e.target.value)}
              placeholder="What you saw, when, which way they went, and anything people nearby should know." />
            <small className="report-count">{story.length} / {STORY_MAX}</small>
          </label>

          <div className="report-field">
            <b className="report-label">Photo (optional)</b>
            {photo ? (
              <div className="report-photo">
                <img src={photo} alt="The photo for this report" />
                <button className="btn btn-ghost btn-sm" type="button" onClick={() => setPhoto(null)}><Icon name="trash" className="icon-sm" />Remove photo</button>
              </div>
            ) : (
              <label className="btn btn-secondary btn-sm report-photo-pick">
                <input ref={fileInput} type="file" id="report-photo" accept="image/jpeg,image/png,image/webp,image/heic" className="sr-only" onChange={(e) => void onPhoto(e.target.files?.[0])} />
                <Icon name="plus" className="icon-sm" />{busy === 'photo' ? 'Preparing…' : 'Add a photo'}
              </label>
            )}
            <p className="hint">Don't show faces, names or license plates. The photo's location and camera details are removed before it is shared.</p>
          </div>

          <label className="field report-field">
            <span>Shown as</span>
            <input className="input" id="report-name" maxLength={40} value={shownAs} onChange={(e) => setShownAs(e.target.value)} />
          </label>

          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="btn btn-danger btn-block ez-big" type="submit" disabled={busy === 'sending' || busy === 'photo'}>
            <Icon name="send" className="icon-sm" />{busy === 'sending' ? 'Sending…' : 'Share the report'}
          </button>
          <p className="hint report-note">Reports are unverified and disappear after 24 hours. Anyone can mark a report as not accurate; three marks hide it.</p>
        </form>
      </div>
    </Floating>
  );
}
