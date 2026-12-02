import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  authenticatedImageBlob, createWeighin, deleteWeighin, deleteWeighinPhoto,
  setWeightConsent, shareWeighinPhoto, updateWeighin, uploadWeighinPhoto, weightHistory,
} from "./api/fitnessChallengesApi";
import type { Challenge, Photo, WeightConsent, WeightHistory } from "./api/fitnessChallengesApi";

const input = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2";
const button = "rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50";

function PrivateImage({ photo }: { photo: Photo }) {
  const [src, setSrc] = useState<string>();
  useEffect(() => {
    let active = true;
    let objectUrl: string | undefined;
    authenticatedImageBlob(photo.thumbnail_url).then((blob) => {
      if (active) { objectUrl = URL.createObjectURL(blob); setSrc(objectUrl); }
    }).catch(() => { if (active) setSrc(undefined); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [photo.thumbnail_url]);
  return src ? <a href={src} target="_blank" rel="noreferrer" aria-label="View shared photo">
    <img src={src} alt="Shared check-in" className="h-20 w-20 rounded object-cover" />
  </a> : null;
}

function HistoryChart({ history }: { history: WeightHistory }) {
  const rows = history.weighins;
  if (rows.length < 2) return <p className="text-sm text-slate-600">Your chart will appear after another check-in.</p>;
  const weights = rows.map((row) => Number(row.weight_lb));
  const low = Math.min(...weights) - 1;
  const high = Math.max(...weights) + 1;
  const points = rows.map((row, index) => {
    const x = 20 + index * 360 / (rows.length - 1);
    const y = 130 - (Number(row.weight_lb) - low) * 110 / (high - low);
    return `${x},${y}`;
  }).join(" ");
  return <svg viewBox="0 0 400 150" role="img" aria-label="Your weight history chart" className="w-full max-w-lg rounded bg-slate-50">
    <polyline points={points} fill="none" stroke="#1d4ed8" strokeWidth="3" />
    {points.split(" ").map((point, index) => { const [cx, cy] = point.split(",");
      return <circle key={rows[index].id} cx={cx} cy={cy} r="4" fill="#1d4ed8" />; })}
  </svg>;
}

export default function WeightChallengePanel({ challenge, userId, refreshChallenge }: {
  challenge: Challenge; userId?: string; refreshChallenge: () => Promise<void>;
}) {
  const member = challenge.participants?.some((person) => person.user_id === userId) || false;
  const [history, setHistory] = useState<WeightHistory | null>(null);
  const [date, setDate] = useState(challenge.today < challenge.start_date ? challenge.start_date
    : challenge.today > challenge.deadline ? challenge.deadline : challenge.today);
  const [weight, setWeight] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function reload() {
    if (member) setHistory(await weightHistory(challenge.id));
    await refreshChallenge();
  }
  useEffect(() => {
    if (!member) { setHistory(null); return; }
    weightHistory(challenge.id).then(setHistory).catch((caught) => setError(String(caught)));
  }, [challenge.id, member]);

  async function save(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const data = { checkin_date: date, weight_lb: Number(weight) };
      const row = editing ? await updateWeighin(challenge.id, editing, data) : await createWeighin(challenge.id, data);
      for (const file of files) await uploadWeighinPhoto(challenge.id, row.id, file);
      setEditing(null); setWeight(""); setFiles([]);
      await reload();
    } catch (caught) { setError(String(caught)); await reload().catch(() => undefined); }
    finally { setBusy(false); }
  }
  async function changeConsent(next: WeightConsent) {
    setBusy(true); setError("");
    try { await setWeightConsent(challenge.id, next); await reload(); }
    catch (caught) { setError(String(caught)); }
    finally { setBusy(false); }
  }
  async function act(task: () => Promise<unknown>) {
    setBusy(true); setError("");
    try { await task(); await reload(); }
    catch (caught) { setError(String(caught)); }
    finally { setBusy(false); }
  }
  const consent = history?.consent;
  const status = history?.checkin_status;
  const statusLabel = status === "recorded" ? "Check-in recorded for this week" : status === "due" ? "Check-in available this week"
    : status === "no_checkin_recorded" ? "No check-in recorded for the last week" : "Check-ins begin on the start date";

  return <div className="space-y-5">
    <section className="rounded-xl border bg-white p-5 shadow-sm">
      <h2 className="text-2xl font-bold">{challenge.name}</h2>
      <p className="text-slate-600">{challenge.start_date} to {challenge.deadline} · Weekly check-in day: {[
        "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][challenge.weekly_checkin_day ?? 0]}</p>
      {challenge.description && <p className="mt-2 whitespace-pre-wrap">{challenge.description}</p>}
      {challenge.target_weight_loss_percent != null && <p className="mt-2">Optional goal: {challenge.target_weight_loss_percent}%</p>}
      <p className="mt-2 text-sm text-slate-600">Check-ins are optional. Your weights and history are private unless you choose specific sharing options below.</p>
    </section>
    {error && <p role="alert" className="rounded bg-red-50 p-3 text-red-700">{error}</p>}
    {member && history && <>
      <section className="space-y-3 rounded-xl border bg-white p-5 shadow-sm">
        <h3 className="text-xl font-bold">Your progress</h3>
        <p>{statusLabel}</p>
        <p>{history.percentage_lost == null ? "Record a starting weight to see your percentage change." :
          `${history.percentage_lost}% change from your starting weight`}</p>
        <HistoryChart history={history} />
        <form onSubmit={save} className="grid gap-3 sm:grid-cols-3">
          <label>Date<input className={input} type="date" min={challenge.start_date} max={challenge.today < challenge.deadline ? challenge.today : challenge.deadline}
            value={date} onChange={(event) => setDate(event.target.value)} required /></label>
          <label>Weight (lb)<input className={input} type="number" min="0.01" max="1000" step="0.01"
            value={weight} onChange={(event) => setWeight(event.target.value)} required /></label>
          <label>Photos (private by default)<input className="block w-full" type="file" accept="image/jpeg,image/png,image/webp" multiple
            onChange={(event) => setFiles(Array.from(event.target.files || []))} /></label>
          <div className="flex gap-3"><button className={button} disabled={busy || challenge.status === "upcoming"}>{editing ? "Save correction" : "Record check-in"}</button>
            {editing && <button type="button" onClick={() => { setEditing(null); setWeight(""); }}>Cancel</button>}</div>
        </form>
        <h4 className="font-semibold">Your check-ins</h4>
        <ul className="space-y-3">{history.weighins.map((row) => <li key={row.id} className="rounded bg-slate-50 p-3">
          <div className="flex flex-wrap items-center gap-3"><span>{row.checkin_date}: {row.weight_lb} lb</span>
            <button className="text-blue-700" onClick={() => { setEditing(row.id); setDate(row.checkin_date); setWeight(String(row.weight_lb)); }}>Correct</button>
            <button className="text-red-700" disabled={busy} onClick={() => { if (window.confirm("Delete this check-in and its photos?")) act(() => deleteWeighin(challenge.id, row.id)); }}>Delete</button></div>
          {row.photos.length > 0 && <div className="mt-2 flex flex-wrap gap-3">{row.photos.map((photo) => <div key={photo.id}>
            <PrivateImage photo={photo} />
            <label className="block text-sm"><input type="checkbox" checked={photo.share_photo} disabled={busy || !consent?.share_percentage}
              onChange={(event) => act(() => shareWeighinPhoto(challenge.id, row.id, photo.id, event.target.checked))} /> Share this photo</label>
            <button className="text-sm text-red-700" disabled={busy} onClick={() => act(() => deleteWeighinPhoto(challenge.id, row.id, photo.id))}>Remove photo</button>
          </div>)}</div>}
        </li>)}</ul>
      </section>
      <section className="space-y-3 rounded-xl border bg-white p-5 shadow-sm">
        <h3 className="text-xl font-bold">Sharing choices</h3>
        <p className="text-sm text-slate-600">Only people you explicitly share with appear in the challenge ranking. Turning off competition removes your shared result and photos, including after the challenge ends.</p>
        <label className="block"><input type="checkbox" checked={consent?.share_percentage || false} disabled={busy}
          onChange={(event) => changeConsent({ share_percentage: event.target.checked, share_current_weight: false, share_absolute_change: false })} /> Show my percentage in the ranking</label>
        <label className="block"><input type="checkbox" checked={consent?.share_current_weight || false} disabled={busy || !consent?.share_percentage}
          onChange={(event) => changeConsent({ ...consent!, share_current_weight: event.target.checked })} /> Also show my current weight</label>
        <label className="block"><input type="checkbox" checked={consent?.share_absolute_change || false} disabled={busy || !consent?.share_percentage}
          onChange={(event) => changeConsent({ ...consent!, share_absolute_change: event.target.checked })} /> Also show my weight change in pounds</label>
      </section>
    </>}
    <section className="rounded-xl border bg-white p-5 shadow-sm">
      <h3 className="text-xl font-bold">{challenge.status === "completed" ? "Completed results" : "Percentage ranking"}</h3>
      <p className="mb-3 text-sm text-slate-600">Only participants who choose to share appear here.</p>
      {challenge.rankings?.length ? <ol className="space-y-3">{challenge.rankings.map((row) => <li key={row.user_id} className="rounded bg-slate-50 p-3">
        <strong>{row.display_name}</strong> · {row.percentage_lost}%
        {row.current_weight_lb != null && <span> · {row.current_weight_lb} lb current weight</span>}
        {row.absolute_change_lb != null && <span> · {row.absolute_change_lb} lb change</span>}
        {row.photos && <div className="mt-2 flex flex-wrap gap-2">{row.photos.map((photo) => <PrivateImage key={photo.id} photo={photo} />)}</div>}
      </li>)}</ol> : <p className="text-slate-600">No results shared yet.</p>}
    </section>
  </div>;
}
