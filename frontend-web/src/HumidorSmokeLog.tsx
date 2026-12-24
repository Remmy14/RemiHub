import type { FormEvent } from 'react';
import type { Placement } from './api/humidorApi';
import { concise, shape } from './humidorState';
import { completeRatings, completedCount, contribution, ratingCategories, ratingTotal, scoreText, validRating } from './humidorRatings';
import type { RatingDraft, RatingKey } from './humidorRatings';

type Props = {
  placement: Placement;
  ratings: RatingDraft;
  setRatings: (value: RatingDraft) => void;
  actionDate: string;
  setActionDate: (value: string) => void;
  notes: string;
  setNotes: (value: string) => void;
  flavorText: string;
  setFlavorText: (value: string) => void;
  otherNotes: string;
  setOtherNotes: (value: string) => void;
  files: File[];
  setFiles: (value: File[]) => void;
  busy: boolean;
  error: string;
  onSubmit: (event: FormEvent) => void;
  onClose: () => void;
};

export default function HumidorSmokeLog({ placement, ratings, setRatings, actionDate, setActionDate, notes, setNotes, flavorText, setFlavorText, otherNotes, setOtherNotes, files, setFiles, busy, error, onSubmit, onClose }: Props) {
  const completed = completedCount(ratings);
  const ready = completeRatings(ratings);
  const total = ratingTotal(ratings);
  const setRating = (key: RatingKey, value: number | null) => setRatings({ ...ratings, [key]: value });
  const stepRating = (key: RatingKey, change: number) => {
    const current = ratings[key];
    const next = current === null ? (change > 0 ? 0.5 : 0) : Math.max(0, Math.min(10, current + change));
    setRating(key, next);
  };

  return <section className="hum-smoke-editor" data-hum-focus={`action-${placement.id}`}>
    <header className="hum-smoke-intro">
      <button type="button" className="hum-smoke-back" onClick={onClose}>← Back to inventory</button>
      <span className="hum-kicker">Smoking journal · {placement.location_name} · {placement.quantity} remaining</span>
      <h1>Log a smoke</h1>
      <p>{concise(placement)} <span>· {shape(placement)}</span></p>
      <p className="hum-smoke-context">From the batch acquired {placement.acquired_on}. One cigar leaves this placement when you save.</p>
      <details className="hum-details"><summary>Full variant and batch</summary><p>{placement.display_label}</p><p>Batch {placement.batch_id} · originally {placement.original_count}</p></details>
    </header>

    <form className="hum-smoke-form" onSubmit={onSubmit}>
      <div className="hum-smoke-score" role="status" aria-live="polite" aria-atomic="true">
        <div><span className="hum-smoke-score-label">{ready ? 'Total score' : 'Score so far'}</span><strong>{scoreText(total)}<small> / 100</small></strong></div>
        <p>{ready ? 'All six ratings complete · ready to save' : `${completed} of 6 rated · ${6 - completed} remaining`}</p>
      </div>

      <div className="hum-smoke-section-head"><div><span className="hum-kicker">01 · The rating</span><h2>How did it smoke?</h2></div><p>Set every category from 0 to 10 in half-point steps. Zero is a rating; an empty field is unfinished.</p></div>
      <div className="hum-rating-list">{ratingCategories.map((category, index) => {
        const value = ratings[category.key];
        const valid = validRating(value);
        return <div className="hum-rating-row" key={category.key}>
          <div className="hum-rating-copy"><span className="hum-rating-number">{String(index + 1).padStart(2, '0')}</span><div><h3 id={`hum-rating-${category.key}`}>{category.label}</h3><p id={`hum-guide-${category.key}`}>{category.guidance}</p></div></div>
          <div className="hum-rating-entry"><div className="hum-rating-control"><button type="button" aria-label={`Decrease ${category.label}`} disabled={value === 0} onClick={() => stepRating(category.key, -0.5)}>−</button><input aria-labelledby={`hum-rating-${category.key}`} aria-describedby={`hum-guide-${category.key} hum-contribution-${category.key}`} type="number" inputMode="decimal" min="0" max="10" step="0.5" value={value ?? ''} onChange={event => setRating(category.key, event.target.value === '' ? null : Number(event.target.value))} placeholder="—" required /><button type="button" aria-label={`Increase ${category.label}`} disabled={value === 10} onClick={() => stepRating(category.key, 0.5)}>+</button></div><span className="hum-rating-range">of 10</span></div>
          <p className={`hum-rating-contribution${valid ? '' : ' is-incomplete'}`} id={`hum-contribution-${category.key}`}>{valid ? `${scoreText(contribution(value, category.weight))} / ${category.weight} points` : `Unrated · up to ${category.weight} points`}</p>
        </div>;
      })}</div>

      <div className="hum-smoke-section-head hum-smoke-notes-head"><div><span className="hum-kicker">02 · The memory</span><h2>Keep the details</h2></div><p>Optional notes and photos stay with this smoke in your private journal.</p></div>
      <div className="hum-smoke-details-grid"><label>Smoked at<input type="datetime-local" value={actionDate} onChange={event => setActionDate(event.target.value)} required /></label><label>Flavors <span>Separate with commas</span><input value={flavorText} onChange={event => setFlavorText(event.target.value)} placeholder="Cocoa, cedar, citrus" /></label></div>
      <label className="hum-smoke-wide-label">Tasting notes<textarea value={notes} onChange={event => setNotes(event.target.value)} placeholder="What stood out?" /></label>
      <label className="hum-smoke-wide-label">Other notes<textarea value={otherNotes} onChange={event => setOtherNotes(event.target.value)} placeholder="Setting, company, or a thought to revisit" /></label>
      <label className="hum-smoke-wide-label">Private photos <span>Up to five</span><input type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={event => setFiles(Array.from(event.target.files ?? []).slice(0, 5))} /></label>
      {files.length > 0 && <p className="hum-smoke-photos">{files.length} {files.length === 1 ? 'photo' : 'photos'} selected. Photos upload after the smoke is confirmed.</p>}
      {error && <p className="hum-notice hum-error" role="alert">{error}</p>}
      <div className="hum-smoke-save"><div><strong>{ready ? `${scoreText(total)} / 100` : `${completed} of 6 rated`}</strong><p>{ready ? 'Your score is ready. Saving removes one cigar from this placement.' : 'Complete every rating to save.'}</p></div><button className="hum-smoke-save-button" type="submit" disabled={busy || !ready}>{busy ? 'Saving…' : 'Save smoke'}</button></div>
    </form>
  </section>;
}
