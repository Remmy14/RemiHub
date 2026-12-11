import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

import { useAuth } from "./auth/AuthProvider";
import { listEnrolledUsers } from "./api/usersApi";
import type { EnrolledUser } from "./api/usersApi";
import {
  authenticatedImageBlob, challenge, challenges, createChallenge, createEntry,
  deleteEntry, deletePhoto, entries, replaceParticipants, updateChallenge,
  updateEntry, uploadPhoto,
} from "./api/fitnessChallengesApi";
import type { Challenge, Entry, Photo } from "./api/fitnessChallengesApi";
import { durationParts, durationSeconds, formatDuration, formatPace } from "./fitnessChallengeDuration";
import { saveExistingChallenge } from "./fitnessChallengeSave";
import WeightChallengePanel from "./WeightChallengePanel";

function PhotoImage({ url, alt, className }: { url: string; alt: string; className: string }) {
  const [src, setSrc] = useState<string>();
  useEffect(() => {
    let active = true;
    let objectUrl: string | undefined;
    authenticatedImageBlob(url).then((blob) => {
      if (!active) return;
      objectUrl = URL.createObjectURL(blob);
      setSrc(objectUrl);
    }).catch(() => { if (active) setSrc(undefined); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [url]);
  return src ? <img src={src} alt={alt} className={className} /> : <div className={`${className} bg-slate-100`} aria-label="Loading photo" />;
}

function PhotoGallery({ photos }: { photos: Photo[] }) {
  const [view, setView] = useState<Photo | null>(null);
  return <>
    {photos.length > 0 && <div className="mt-3 flex flex-wrap gap-2">
      {photos.map((photo) => <button key={photo.id} type="button" onClick={() => setView(photo)} aria-label="Open photo">
        <PhotoImage url={photo.thumbnail_url} alt="Activity photo" className="h-20 w-20 rounded-lg object-cover" />
      </button>)}
    </div>}
    {view && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/90 p-4" role="dialog" aria-modal="true" aria-label="Activity photo viewer">
      <button className="absolute right-4 top-4 rounded bg-white px-3 py-2 font-semibold" onClick={() => setView(null)}>Close</button>
      <PhotoImage url={view.original_url} alt="Larger activity photo" className="max-h-[85vh] max-w-full object-contain" />
    </div>}
  </>;
}

const inputClass = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base";
const buttonClass = "rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50";
const dateToday = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
};
const label = (name: string | null, email: string) => name || email;
const miles = (value: number) => Number(value).toFixed(2);
const steps = (value: number) => Number(value).toLocaleString("en-US", { maximumFractionDigits: 0 });

export default function FitnessChallengesScreen() {
  const { user } = useAuth();
  const admin = user?.role === "admin";
  const [list, setList] = useState<Challenge[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const selectedRef = useRef<string | null>(null);
  const [detail, setDetail] = useState<Challenge | null>(null);
  const [feed, setFeed] = useState<Entry[]>([]);
  const [offset, setOffset] = useState(0);
  const [users, setUsers] = useState<EnrolledUser[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [showAdmin, setShowAdmin] = useState(false);
  const [editingChallenge, setEditingChallenge] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [activity, setActivity] = useState("Walking");
  const [challengeType, setChallengeType] = useState<Challenge["challenge_type"]>("cumulative_distance");
  const [activityDescription, setActivityDescription] = useState("");
  const [weeklyGoal, setWeeklyGoal] = useState("3");
  const [checkinDay, setCheckinDay] = useState("0");
  const [weightGoal, setWeightGoal] = useState("");
  const [competitionMode, setCompetitionMode] = useState<"most_steps" | "first_to_goal">("most_steps");
  const [stepGoal, setStepGoal] = useState("");
  const [startDate, setStartDate] = useState(dateToday());
  const [deadline, setDeadline] = useState(dateToday());
  const [target, setTarget] = useState("50");
  const [participantIds, setParticipantIds] = useState<string[]>([]);
  const [editingEntry, setEditingEntry] = useState<string | null>(null);
  const [entryDate, setEntryDate] = useState(dateToday());
  const [distance, setDistance] = useState("");
  const [stepCount, setStepCount] = useState("");
  const [workoutDetails, setWorkoutDetails] = useState("");
  const [durationHours, setDurationHours] = useState("");
  const [durationMinutes, setDurationMinutes] = useState("");
  const [durationRemainingSeconds, setDurationRemainingSeconds] = useState("");
  const [notes, setNotes] = useState("");
  const [files, setFiles] = useState<File[]>([]);

  async function loadList() {
    const rows = await challenges(); setList(rows);
    if (selected && !rows.some((row) => row.id === selected)) {
      selectedRef.current = null;
      setSelected(null); setDetail(null); setFeed([]);
    }
  }
  const loadDetail = useCallback(async (id: string) => {
    const item = await challenge(id);
    const rows = item.challenge_type === "percentage_weight_loss" ? [] : await entries(id);
    if (selectedRef.current === id) {
      setDetail(item); setFeed(rows); setOffset(rows.length);
    }
    return item;
  }, []);
  const selectChallenge = useCallback(async (id: string, closeAdminForm = true) => {
    selectedRef.current = id;
    setError(""); setSelected(id);
    if (closeAdminForm) setShowAdmin(false);
    try {
      const item = await loadDetail(id);
      if (selectedRef.current === id) setEntryDate(item.today);
    } catch (caught) { if (selectedRef.current === id) setError(String(caught)); }
  }, [loadDetail]);
  useEffect(() => {
    let active = true;
    challenges().then((rows) => {
      if (!active) return;
      setList(rows);
      const firstActive = rows.find((row) => row.status === "active");
      if (firstActive && selectedRef.current === null) void selectChallenge(firstActive.id, false);
    }).catch((caught) => { if (active) setError(String(caught)); });
    if (admin) listEnrolledUsers().then(setUsers).catch((caught) => setError(String(caught)));
    return () => { active = false; };
  }, [admin, selectChallenge]);
  function beginAdmin(item?: Challenge) {
    setEditingChallenge(Boolean(item)); setShowAdmin(true);
    setName(item?.name || ""); setDescription(item?.description || "");
    setChallengeType(item?.challenge_type || "cumulative_distance");
    setActivity(item?.activity || "Walking"); setActivityDescription(item?.activity_description || "");
    setWeeklyGoal(String(item?.required_workouts_per_week || 3)); setStartDate(item?.start_date || dateToday());
    setCheckinDay(String(item?.weekly_checkin_day ?? 0)); setWeightGoal(item?.target_weight_loss_percent == null ? "" : String(item.target_weight_loss_percent));
    setCompetitionMode(item?.competition_mode || "most_steps"); setStepGoal(item?.target_steps == null ? "" : String(item.target_steps));
    setDeadline(item?.deadline || dateToday()); setTarget(String(item?.target_distance_miles || 50));
    setParticipantIds(item?.participants?.map((person) => person.user_id) || []);
  }
  async function saveChallenge(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const data = { name, description: description || null, start_date: startDate, deadline,
        ...(challengeType === "percentage_weight_loss"
          ? { weekly_checkin_day: Number(checkinDay), target_weight_loss_percent: weightGoal ? Number(weightGoal) : null }
          : challengeType === "weekly_workouts"
          ? { activity_description: activityDescription || null, required_workouts_per_week: Number(weeklyGoal) }
          : challengeType === "cumulative_steps"
          ? { competition_mode: competitionMode, target_steps: stepGoal ? Number(stepGoal) : null }
          : { activity, target_distance_miles: Number(target) }) };
      if (editingChallenge && selected) {
        const originalIds = detail?.participants?.map((person) => person.user_id) || [];
        const { details, participantsFailed, participantsError } = await saveExistingChallenge(
          selected, data, participantIds, originalIds, updateChallenge, replaceParticipants,
        );
        if (participantsFailed) {
          // PATCH committed independently of PUT. Show its saved values even if refresh fails.
          setDetail((old) => old?.id === selected ? { ...old, ...details } : old);
          setList((old) => old.map((item) => item.id === selected ? { ...item, ...details } : item));
          const persisted = await challenge(selected).catch(() => null);
          if (persisted) {
            setDetail(persisted);
            beginAdmin(persisted);
          } else if (detail) {
            beginAdmin({ ...detail, ...details });
          }
          await loadList().catch(() => undefined);
          setError(`Challenge details were saved, but participants could not be updated: ${String(participantsError)}`);
          return;
        }
        await loadDetail(selected);
      } else {
        const created = await createChallenge({ ...data, challenge_type: challengeType, participant_ids: participantIds });
        await loadList(); await selectChallenge(created.id);
      }
      await loadList(); setShowAdmin(false);
    } catch (caught) { setError(String(caught)); } finally { setBusy(false); }
  }
  function editActivity(entry?: Entry) {
    setEditingEntry(entry?.id || null); setEntryDate(entry?.activity_date || detail?.today || dateToday());
    setDistance(entry?.distance_miles != null ? String(entry.distance_miles) : "");
    setStepCount(entry?.step_count != null ? String(entry.step_count) : "");
    setWorkoutDetails(entry?.workout_details || "");
    const [hours, minutes, seconds] = durationParts(entry?.duration_seconds ?? null);
    setDurationHours(hours); setDurationMinutes(minutes); setDurationRemainingSeconds(seconds);
    setNotes(entry?.notes || ""); setFiles([]);
  }
  async function saveEntry(event: FormEvent) {
    event.preventDefault(); if (!selected) return;
    setBusy(true); setError("");
    try {
      if (detail?.challenge_type === "cumulative_steps" && (!/^\d+$/.test(stepCount) || Number(stepCount) > 2147483647)) {
        throw new Error("Enter a whole step count from 0 to 2,147,483,647");
      }
      const totalDurationSeconds = durationSeconds(durationHours, durationMinutes, durationRemainingSeconds);
      const data = { activity_date: entryDate,
        ...(detail?.challenge_type === "weekly_workouts" ? { workout_details: workoutDetails || null }
          : detail?.challenge_type === "cumulative_steps" ? { step_count: Number(stepCount) }
          : { distance_miles: Number(distance) }),
        ...(detail?.challenge_type === "cumulative_steps" ? {} : { duration_seconds: totalDurationSeconds }), notes: notes || null };
      const saved = editingEntry ? await updateEntry(selected, editingEntry, data) : await createEntry(selected, data);
      setEditingEntry(saved.id);
      for (const file of files) await uploadPhoto(selected, saved.id, file);
      editActivity(); await loadDetail(selected); await loadList();
    } catch (caught) {
      setError(String(caught));
      await loadDetail(selected).catch(() => undefined);
    } finally { setBusy(false); }
  }
  async function removeEntry(entryId: string) {
    if (!selected || !window.confirm("Delete this entry and its photos?")) return;
    try { await deleteEntry(selected, entryId); await Promise.all([loadDetail(selected), loadList()]); }
    catch (caught) { setError(String(caught)); }
  }
  async function removePhoto(entryId: string, photoId: string) {
    if (!selected || !window.confirm("Remove this photo?")) return;
    try { await deletePhoto(selected, entryId, photoId); await loadDetail(selected); } catch (caught) { setError(String(caught)); }
  }
  async function more() {
    if (!selected) return;
    try { const next = await entries(selected, offset); setFeed((old) => [...old, ...next]); setOffset(offset + next.length); }
    catch (caught) { setError(String(caught)); }
  }

  return <main className="mx-auto max-w-6xl space-y-6 px-4 py-6 text-slate-900 sm:px-6">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h1 className="text-3xl font-black">Fitness Challenges</h1><p className="text-slate-600">Shared goals and activity history.</p></div>
      {admin && <button className={buttonClass} onClick={() => beginAdmin()}>Create challenge</button>}
    </div>
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-700">{error}</p>}
    {showAdmin && <form onSubmit={saveChallenge} className="space-y-4 rounded-xl border bg-white p-5 shadow-sm">
      <h2 className="text-xl font-bold">{editingChallenge ? "Manage challenge" : "New challenge"}</h2>
      {!editingChallenge && <label className="block">Goal type<select className={inputClass} value={challengeType} onChange={(e) => setChallengeType(e.target.value as Challenge["challenge_type"])}>
        <option value="cumulative_distance">Cumulative distance</option><option value="weekly_workouts">Weekly workouts</option>
        <option value="percentage_weight_loss">Percentage weight loss</option><option value="cumulative_steps">Steps</option>
      </select></label>}
      <div className="grid gap-4 sm:grid-cols-2">
        <label>Name<input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} required maxLength={160} /></label>
        {challengeType === "cumulative_distance" && <label>Activity<input className={inputClass} value={activity} onChange={(e) => setActivity(e.target.value)} required maxLength={100} /></label>}
        <label>Start date<input className={inputClass} type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} required /></label>
        <label>Deadline<input className={inputClass} type="date" min={startDate} value={deadline} onChange={(e) => setDeadline(e.target.value)} required /></label>
        {challengeType === "cumulative_distance" ? <label>Target miles per participant<input className={inputClass} type="number" min="0.01" step="0.01" value={target} onChange={(e) => setTarget(e.target.value)} required /></label>
          : challengeType === "weekly_workouts" ? <label>Required workouts per week<input className={inputClass} type="number" min="1" max="1000" step="1" value={weeklyGoal} onChange={(e) => setWeeklyGoal(e.target.value)} required /></label>
          : challengeType === "cumulative_steps" ? <><label>Competition mode<select className={inputClass} value={competitionMode} onChange={(e) => setCompetitionMode(e.target.value as "most_steps" | "first_to_goal")}>
              <option value="most_steps">Most steps at deadline</option><option value="first_to_goal">First to goal</option>
            </select></label><label>Step goal {competitionMode === "first_to_goal" ? "(required)" : "(optional)"}<input className={inputClass} type="number" min="1" max="2147483647" step="1" value={stepGoal} onChange={(e) => setStepGoal(e.target.value)} required={competitionMode === "first_to_goal"} /></label></>
          : <><label>Weekly check-in day<select className={inputClass} value={checkinDay} onChange={(e) => setCheckinDay(e.target.value)}>
            {["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((day, index) => <option key={day} value={index}>{day}</option>)}
          </select></label><label>Percentage goal (optional)<input className={inputClass} type="number" min="0.01" max="100" step="0.01" value={weightGoal} onChange={(e) => setWeightGoal(e.target.value)} /></label></>}
      </div>
      {challengeType === "weekly_workouts" && <label className="block">Activity description (optional)<textarea className={inputClass} value={activityDescription} onChange={(e) => setActivityDescription(e.target.value)} maxLength={4000} /></label>}
      <label className="block">Description (optional)<textarea className={inputClass} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={4000} /></label>
      <fieldset><legend className="font-semibold">Participants (select at least one enrolled user)</legend>
        <div className="grid max-h-48 gap-2 overflow-y-auto rounded-lg border p-3 sm:grid-cols-2">
          {users.filter((person) => person.is_active).map((person) => <label key={person.id} className="flex items-center gap-2">
            <input type="checkbox" checked={participantIds.includes(person.id)} onChange={(e) => setParticipantIds((old) => e.target.checked ? [...old, person.id] : old.filter((id) => id !== person.id))} />
            <span>{label(person.display_name, person.email)}</span>
          </label>)}
        </div>
      </fieldset>
      <div className="flex gap-2"><button className={buttonClass} disabled={busy || participantIds.length === 0}>Save challenge</button><button type="button" onClick={() => setShowAdmin(false)}>Cancel</button></div>
    </form>}
    <div className="grid gap-6 lg:grid-cols-[18rem_1fr]">
      <aside className="space-y-4">
        {(["active", "upcoming", "completed"] as const).map((status) => <section key={status}>
          <h2 className="mb-2 text-lg font-bold capitalize">{status}</h2>
          <div className="space-y-2">{list.filter((item) => item.status === status).map((item) => <button key={item.id} onClick={() => selectChallenge(item.id)}
            className={`w-full rounded-xl border p-3 text-left shadow-sm ${selected === item.id ? "border-blue-600 bg-blue-50" : "bg-white"}`}>
            <span className="block font-bold">{item.name}</span><span className="text-sm text-slate-600">{item.challenge_type === "percentage_weight_loss" ? "Private check-ins · opt-in ranking" : item.challenge_type === "weekly_workouts" ? `${item.required_workouts_per_week} workouts/week` : item.challenge_type === "cumulative_steps" ? item.competition_mode === "first_to_goal" ? `First to ${steps(item.target_steps || 0)} steps` : "Most steps" : `${item.activity} · ${miles(item.target_distance_miles || 0)} miles`} · Ends {item.deadline}</span>
            {item.challenge_type !== "percentage_weight_loss" && item.participants?.map((person) => <span key={person.user_id} className="mt-2 block text-xs text-slate-600">
              <span className="flex justify-between gap-2"><span>{label(person.display_name, person.email)}</span><span>{item.challenge_type === "cumulative_steps" ? `${steps(person.total_steps ?? 0)} steps` : item.challenge_type === "weekly_workouts" ? person.current_week ? `${person.current_week.workout_count}/${person.current_week.required_workouts} this week` : `${person.total_workouts ?? 0} workouts` : `${miles(person.total_distance_miles || 0)} mi · ${person.percent_complete}%`}</span></span>
              {item.challenge_type !== "cumulative_steps" && <span className="mt-1 block h-2 rounded-full bg-slate-200"><span className="block h-full rounded-full bg-blue-600" style={{ width: `${Math.min(100, person.percent_complete ?? person.current_week?.percent_complete ?? 0)}%` }} /></span>}
            </span>)}
          </button>)}</div>
        </section>)}
        {list.length === 0 && <p className="text-slate-600">No challenges available yet.</p>}
      </aside>
      <div className="space-y-6">
        {detail?.challenge_type === "percentage_weight_loss" ? <>
          {admin && <button className="font-semibold text-blue-700" onClick={() => beginAdmin(detail)}>Manage challenge</button>}
          <WeightChallengePanel key={detail.id} challenge={detail} userId={user?.id} refreshChallenge={async () => { await loadDetail(detail.id); await loadList(); }} />
        </> : detail ? <>
          <section className="rounded-xl border bg-white p-5 shadow-sm">
            <div className="flex flex-wrap justify-between gap-2"><div><h2 className="text-2xl font-black">{detail.name}</h2><p className="text-slate-600">{detail.start_date} to {detail.deadline} · {detail.challenge_type === "weekly_workouts" ? `${detail.required_workouts_per_week} workouts/week` : detail.challenge_type === "cumulative_steps" ? detail.competition_mode === "first_to_goal" ? `First to ${steps(detail.target_steps || 0)} steps` : "Most steps at deadline" : `${detail.activity} · ${miles(detail.target_distance_miles || 0)} miles each`}</p></div>
              {admin && <button className="font-semibold text-blue-700" onClick={() => beginAdmin(detail)}>Manage</button>}</div>
            {detail.description && <p className="mt-3 whitespace-pre-wrap">{detail.description}</p>}
            {detail.activity_description && <p className="mt-3 whitespace-pre-wrap text-slate-600">{detail.activity_description}</p>}
            {detail.challenge_type === "cumulative_steps" && detail.competition_result && <div className="mt-4 rounded-lg bg-blue-50 p-3 text-sm">
              <strong>{detail.competition_result.status === "decided" ? "Winner" : detail.competition_result.status === "no_winner" ? "No winner" : "Current leader"}</strong>{detail.competition_result.status === "decided" && detail.competition_result.winner_ids.length > 1 ? "s" : ""}: {detail.competition_result.status === "no_winner" ? "No participant reached the goal by the deadline." : detail.competition_result.status === "decided" ? detail.participants?.filter((person) => detail.competition_result?.winner_ids.includes(person.user_id)).map((person) => label(person.display_name, person.email)).join(", ") : detail.participants?.filter((person) => person.total_steps === detail.competition_result?.leading_steps).map((person) => label(person.display_name, person.email)).join(", ")}
              {detail.competition_result.winning_date && <span> · Reached goal on {detail.competition_result.winning_date}</span>}
            </div>}
            <div className="mt-5 grid gap-3 sm:grid-cols-2">{detail.participants?.map((person) => <div key={person.user_id} className="rounded-lg bg-slate-50 p-3">
              <div className="flex justify-between gap-2"><strong>{label(person.display_name, person.email)}</strong><span>{detail.challenge_type === "cumulative_steps" ? `#${person.rank} · ${steps(person.total_steps ?? 0)} steps` : detail.challenge_type === "weekly_workouts" ? `${person.total_workouts ?? 0} total workouts` : `${miles(person.total_distance_miles || 0)} mi`}</span></div>
              {detail.challenge_type === "cumulative_steps" ? <>
                <p className="mt-2 text-sm">{steps(person.daily_average_steps ?? 0)} steps/day · {steps(person.steps_behind_leader ?? 0)} behind leader</p>
                <p className="mt-1 text-sm text-slate-600">{person.recorded_days ?? 0} recorded days ({person.zero_step_days ?? 0} with zero steps) · {person.unreported_elapsed_days ?? 0} unreported elapsed days</p>
                {detail.target_steps != null && <><div className="mt-2 h-3 rounded-full bg-slate-200" role="progressbar" aria-valuenow={person.goal_percent_complete ?? 0} aria-valuemin={0} aria-valuemax={100} aria-label={`${label(person.display_name, person.email)} step goal progress`}><div className="h-full rounded-full bg-blue-600" style={{ width: `${person.goal_percent_complete ?? 0}%` }} /></div><p className="mt-1 text-sm">{person.goal_percent_complete}% of {steps(detail.target_steps)} steps · {steps(person.steps_to_goal ?? 0)} remaining{person.goal_reached_on ? ` · Reached ${person.goal_reached_on}` : ""}</p></>}
              </> : detail.challenge_type === "weekly_workouts" ? <>
                <p className="mt-2 text-sm">{person.current_week ? `${person.current_week.workout_count}/${person.current_week.required_workouts} this week (${person.current_week.eligible_start}–${person.current_week.eligible_end})` : "No active week"}</p>
                {person.current_week && <div className="mt-2 h-3 rounded-full bg-slate-200" role="progressbar" aria-valuenow={person.current_week.percent_complete} aria-valuemin={0} aria-valuemax={100} aria-label={`${label(person.display_name, person.email)} weekly progress`}><div className="h-full rounded-full bg-blue-600" style={{ width: `${person.current_week.percent_complete}%` }} /></div>}
                <p className="mt-2 text-sm text-slate-600">{person.successful_weeks}/{person.completed_weeks} successful weeks ({person.success_percentage}%) · Current streak {person.current_success_streak} · Longest streak {person.longest_success_streak}</p>
                <details className="mt-2 text-sm"><summary className="cursor-pointer font-semibold">Weekly results</summary><ul className="mt-2 space-y-1">{person.weekly_results?.map((week) => <li key={week.week_start}>{week.eligible_start}–{week.eligible_end}: {week.workout_count}/{week.required_workouts} {week.successful ? "✓" : "Not met"}</li>)}{person.weekly_results?.length === 0 && <li>No completed weeks yet.</li>}</ul></details>
              </> : <>
                <div className="mt-2 h-3 rounded-full bg-slate-200" role="progressbar" aria-valuenow={Math.min(100, person.percent_complete || 0)} aria-valuemin={0} aria-valuemax={100} aria-label={`${label(person.display_name, person.email)} progress`}><div className="h-full rounded-full bg-blue-600" style={{ width: `${Math.min(100, person.percent_complete || 0)}%` }} /></div>
                <p className="mt-1 text-sm text-slate-600">{person.percent_complete}% complete · {miles(person.remaining_miles || 0)} mi remaining · {person.average_daily_miles_needed == null ? "Deadline passed" : `${miles(person.average_daily_miles_needed)} mi/day needed`}</p>
              </>}
            </div>)}</div>
          </section>
          {(detail.participants?.some((person) => person.user_id === user?.id) && !(detail.challenge_type === "weekly_workouts" && detail.status === "upcoming")) && <form onSubmit={saveEntry} className="space-y-3 rounded-xl border bg-white p-5 shadow-sm">
            <h3 className="text-xl font-bold">{editingEntry ? detail.challenge_type === "cumulative_steps" ? "Edit daily steps" : "Edit activity" : detail.challenge_type === "cumulative_steps" ? "Log daily steps" : detail.challenge_type === "weekly_workouts" ? "Log workout" : "Log activity"}</h3>
            <div className="grid gap-3 sm:grid-cols-3">
              <label>Date<input className={inputClass} type="date" min={detail.start_date} max={detail.challenge_type !== "cumulative_distance" && detail.today < detail.deadline ? detail.today : detail.deadline} value={entryDate} onChange={(e) => setEntryDate(e.target.value)} required /></label>
              {detail.challenge_type === "cumulative_distance" && <label>Distance (miles)<input className={inputClass} type="number" min="0.01" step="0.01" value={distance} onChange={(e) => setDistance(e.target.value)} required /></label>}
              {detail.challenge_type === "cumulative_steps" && <label>Steps for this day<input className={inputClass} type="number" min="0" max="2147483647" step="1" value={stepCount} onChange={(e) => setStepCount(e.target.value)} required /></label>}
              {detail.challenge_type !== "cumulative_steps" && <fieldset className="sm:col-span-3"><legend>Duration (optional)</legend><div className="grid grid-cols-3 gap-2">
                <label>Hours<input className={inputClass} type="number" min="0" max="240" step="1" value={durationHours} onChange={(e) => setDurationHours(e.target.value)} /></label>
                <label>Minutes<input className={inputClass} type="number" min="0" max="59" step="1" value={durationMinutes} onChange={(e) => setDurationMinutes(e.target.value)} /></label>
                <label>Seconds<input className={inputClass} type="number" min="0" max="59" step="1" value={durationRemainingSeconds} onChange={(e) => setDurationRemainingSeconds(e.target.value)} /></label>
              </div></fieldset>}
            </div>
            {detail.challenge_type === "weekly_workouts" && <label className="block">Workout details (optional)<textarea className={inputClass} value={workoutDetails} onChange={(e) => setWorkoutDetails(e.target.value)} maxLength={4000} /></label>}
            <label className="block">Notes (optional)<textarea className={inputClass} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={4000} /></label>
            <label className="block">Photos (optional)<input className="block w-full" type="file" accept="image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif" multiple onChange={(e) => setFiles(Array.from(e.target.files || []))} /></label>
            {editingEntry && <div className="flex flex-wrap gap-2">{feed.find((entry) => entry.id === editingEntry)?.photos.map((photo) => <button key={photo.id} type="button" className="text-sm text-red-700" onClick={() => removePhoto(editingEntry, photo.id)}>Remove photo</button>)}</div>}
            <div className="flex gap-3"><button className={buttonClass} disabled={busy}>Save {detail.challenge_type === "cumulative_steps" ? "steps" : detail.challenge_type === "weekly_workouts" ? "workout" : "activity"}</button>{editingEntry && <button type="button" onClick={() => editActivity()}>Cancel edit</button>}</div>
          </form>}
          <section><h3 className="mb-3 text-xl font-bold">{detail.challenge_type === "cumulative_steps" ? "Daily steps history" : "Activity history"}</h3><div className="space-y-3">{feed.map((entry) => <article key={entry.id} className="rounded-xl border bg-white p-4 shadow-sm">
            <div className="flex flex-wrap justify-between gap-2"><strong>{label(entry.display_name, entry.email)}</strong><span className="text-slate-600">{entry.activity_date}</span></div>
            <p className="mt-1 font-semibold">{entry.step_count != null ? `${steps(entry.step_count)} steps` : entry.distance_miles != null ? `${miles(entry.distance_miles)} miles` : "Workout"}{entry.duration_seconds != null ? ` · Duration ${formatDuration(entry.duration_seconds)}` : ""}{formatPace(entry.duration_seconds, entry.distance_miles) ? ` · Pace ${formatPace(entry.duration_seconds, entry.distance_miles)}` : ""}</p>
            {entry.workout_details && <p className="mt-2 whitespace-pre-wrap">{entry.workout_details}</p>}
            {entry.notes && <p className="mt-2 whitespace-pre-wrap">{entry.notes}</p>}
            <PhotoGallery photos={entry.photos} />
            {entry.user_id === user?.id && <div className="mt-3 flex gap-4 text-sm font-semibold text-blue-700"><button onClick={() => editActivity(entry)}>Edit</button><button className="text-red-700" onClick={() => removeEntry(entry.id)}>Delete</button></div>}
          </article>)}{feed.length === 0 && <p className="text-slate-600">No activities logged yet.</p>}</div>
            {offset > 0 && offset % 50 === 0 && <button className="mt-4 text-blue-700" onClick={more}>Load more</button>}
          </section>
        </> : <p className="rounded-xl border bg-white p-6 text-slate-600">Choose a challenge to see progress and activity.</p>}
      </div>
    </div>
  </main>;
}
