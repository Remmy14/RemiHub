import { useCallback, useEffect, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";

import { enrollMember, listEnrolledUsers, updateMemberAccess } from "./api/usersApi";
import type { EnrolledUser } from "./api/usersApi";
import { loadLandingPageSettings, saveLandingPageSettings } from "./api/landingPageSettingsApi";
import type { LandingPageSettings } from "./api/landingPageSettingsApi";
import { loadCodexQuotaAlertSettings, saveCodexQuotaAlertSettings } from "./api/codexQuotaAlertSettingsApi";
import { parseCodexAlertThreshold } from "./codexQuotaAlertPresentation";
import { loadPacePreference, savePacePreference, syntheticPacePreferences } from "./api/pacePreferencesApi";
import type { PacePreference } from "./api/pacePreferencesApi";
import { useAuth } from "./auth/AuthProvider";
import { PACE_TOLERANCE_KEY, parsePaceTolerance } from "./usageMetrics";
import { accountStatusLabel, grantOptions, lastLoginLabel, replacementGrants } from "./userManagementPresentation";

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "The request could not be completed.";
}

type SettingsTab = "portal" | "users";
const settingsTabs: Array<{ id: SettingsTab; label: string }> = [
  { id: "portal", label: "Portal" },
  { id: "users", label: "User Management" },
];

function PaceToleranceSettingsSection() {
  const { user } = useAuth();
  const [preference, setPreference] = useState<PacePreference | null>(null);
  const [draft, setDraft] = useState("2");
  const [legacy, setLegacy] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const parsed = parsePaceTolerance(draft);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setPreference(null);
    void loadPacePreference(user?.id).then((next) => {
      if (!active) return;
      if (!Number.isInteger(next.pace_tolerance_points) || next.pace_tolerance_points < 0 || next.pace_tolerance_points > 100) {
        throw new Error("Invalid tolerance from server");
      }
      setPreference(next);
      setDraft(String(next.pace_tolerance_points));
      setError(null);
      try { setLegacy(parsePaceTolerance(window.localStorage.getItem(PACE_TOLERANCE_KEY))); }
      catch { setLegacy(null); }
    }).catch((caught: unknown) => { if (active) setError(errorMessage(caught)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [user?.id, attempt]);

  async function persist(points: number, importIfUnset: boolean) {
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const saved = await savePacePreference(points, importIfUnset, user?.id);
      setPreference(saved);
      setDraft(String(saved.pace_tolerance_points));
      setLegacy(null);
      try { window.localStorage.removeItem(PACE_TOLERANCE_KEY); } catch { /* Browser storage can be disabled. */ }
      setMessage(importIfUnset && saved.pace_tolerance_points !== points
        ? "A newer server setting was kept." : "On-pace tolerance saved.");
    } catch (caught) { setError(errorMessage(caught)); }
    finally { setSaving(false); }
  }

  return <section aria-labelledby="codex-pace-heading" className="mt-6 rounded-lg border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
    <h2 id="codex-pace-heading" className="text-xl font-bold">Codex weekly pace</h2>
    <p id="codex-pace-help" className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
      On-pace tolerance is measured in percentage points. A weekly reading within ±2 points of its target is On pace by default. This changes only the pace label, not your allowance or reset alerts.
    </p>
    {syntheticPacePreferences && <p className="mt-2 text-xs font-semibold text-blue-800">Synthetic QA preference, saved only in this browser.</p>}
    {loading && <p role="status" className="mt-4 text-sm text-slate-600">Loading tolerance…</p>}
    {!loading && !preference && <button type="button" className="button mt-4" onClick={() => setAttempt((value) => value + 1)}>Retry loading</button>}
    {preference && <form className="mt-5" onSubmit={(event) => { event.preventDefault(); if (parsed !== null) void persist(parsed, false); }}>
      <label htmlFor="codex-pace-points" className="block text-sm font-semibold text-slate-900">On-pace tolerance (percentage points)</label>
      <div className="mt-2 flex max-w-44 items-center rounded-md border border-slate-300 bg-white focus-within:ring-2 focus-within:ring-blue-200">
        <span aria-hidden="true" className="pl-3 text-slate-600">±</span>
        <input id="codex-pace-points" type="text" inputMode="numeric" autoComplete="off" value={draft}
          aria-invalid={parsed === null} aria-describedby={`codex-pace-help${parsed === null ? " codex-pace-validation" : ""}`}
          onChange={(event) => { setDraft(event.target.value); setMessage(null); }}
          disabled={saving} className="min-w-0 w-full rounded-md px-3 py-2 text-base outline-none disabled:bg-slate-100" />
      </div>
      {parsed === null && <p id="codex-pace-validation" role="alert" className="mt-2 text-sm text-red-700">Enter a whole number from 0 to 100.</p>}
      <button type="submit" className="button mt-4" disabled={saving || parsed === null || parsed === preference.pace_tolerance_points}>
        {saving ? "Saving…" : "Save tolerance"}
      </button>
      {!preference.pace_tolerance_is_set && legacy !== null && <div className="mt-5 rounded-md border border-blue-200 bg-blue-50 p-4 text-sm text-blue-950">
        <p>This browser has an older ±{legacy} point value without an account label. Confirm that it belongs to {user?.email || "this account"} before importing it.</p>
        <button type="button" className="mt-3 rounded-md border border-blue-700 px-3 py-2 font-semibold hover:bg-blue-100" disabled={saving}
          onClick={() => void persist(legacy, true)}>Use this browser value</button>
      </div>}
      {message && <p role="status" className="mt-3 text-sm font-semibold text-emerald-700">{message}</p>}
    </form>}
    {error && <p role="alert" className="mt-3 text-sm text-red-700">Could not load or save tolerance: {error}</p>}
  </section>;
}

function CodexQuotaAlertSettingsSection() {
  const [saved, setSaved] = useState<number | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const parsed = draft === null ? null : parseCodexAlertThreshold(draft);
  const valid = parsed !== null;
  const changed = parsed !== null && parsed !== saved;

  useEffect(() => {
    let active = true;
    void loadCodexQuotaAlertSettings().then((settings) => {
      if (active) {
        setSaved(settings.threshold_percent);
        setDraft(String(settings.threshold_percent));
        setLoadError(null);
      }
    }).catch((caught: unknown) => {
      if (active) setLoadError(errorMessage(caught));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [loadAttempt]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (parsed === null || !changed || saving) return;
    setSaving(true);
    setSaveError(null);
    setMessage(null);
    try {
      const updated = await saveCodexQuotaAlertSettings(parsed);
      setSaved(updated.threshold_percent);
      setDraft(String(updated.threshold_percent));
      setMessage("Codex alert threshold saved.");
    } catch (caught) {
      setSaveError(errorMessage(caught));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section aria-labelledby="codex-alert-heading" className="mt-6 rounded-lg border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <h2 id="codex-alert-heading" className="text-xl font-bold">Codex usage reset alerts</h2>
      <p id="codex-alert-help" className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
        An observed five-hour or weekly allowance qualifies when its percent remaining is at or below this setting. Active admins receive one notification when that allowance resets to 100% remaining and usage data is available. Reaching the threshold alone sends nothing.
      </p>
      {loading && <p role="status" className="mt-5 text-sm text-slate-600">Loading alert threshold…</p>}
      {!loading && loadError && draft === null && (
        <div className="mt-5">
          <p role="alert" className="text-sm text-red-700">Could not load the alert threshold: {loadError}</p>
          <button type="button" className="button mt-3" onClick={() => { setLoading(true); setLoadError(null); setLoadAttempt((current) => current + 1); }}>Retry loading</button>
        </div>
      )}
      {draft !== null && (
        <form onSubmit={save} className="mt-5">
          <label htmlFor="codex-alert-percent" className="block text-sm font-semibold text-slate-900">Allowance remaining threshold (%)</label>
          <div className="mt-2 flex w-full max-w-40 items-center rounded-md border border-slate-300 bg-white focus-within:border-blue-600 focus-within:ring-2 focus-within:ring-blue-200">
            <input id="codex-alert-percent" type="text" inputMode="numeric" autoComplete="off" value={draft}
              aria-invalid={!valid} aria-describedby={`codex-alert-help codex-alert-example${!valid ? " codex-alert-validation" : ""}`}
              onChange={(event) => { setDraft(event.target.value); setSaveError(null); setMessage(null); }}
              disabled={saving} className="min-w-0 w-full rounded-l-md px-3 py-2 text-base text-slate-950 outline-none disabled:bg-slate-100" />
            <span aria-hidden="true" className="pr-3 text-sm font-semibold text-slate-600">%</span>
          </div>
          {!valid && <p id="codex-alert-validation" role="alert" className="mt-2 text-sm text-red-700">Enter a whole percentage from 1 to 100.</p>}
          <p id="codex-alert-example" className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
            At 95%, 96% remaining does not qualify; 95% and 6% do. At 100%, any observed usage qualifies, but an untouched allowance never does.
          </p>
          <button type="submit" disabled={!changed || saving} className="button mt-4 w-full disabled:cursor-not-allowed disabled:bg-slate-400 sm:w-auto">
            {saving ? "Saving…" : "Save alert threshold"}
          </button>
          {saveError && <p role="alert" className="mt-3 text-sm text-red-700">Could not save the alert threshold: {saveError} Check your connection and try again.</p>}
          {message && <p role="status" className="mt-3 text-sm font-semibold text-emerald-700">{message}</p>}
        </form>
      )}
    </section>
  );
}

function LandingPageSettingsSection() {
  const [saved, setSaved] = useState<LandingPageSettings | null>(null);
  const [draft, setDraft] = useState<LandingPageSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void loadLandingPageSettings().then((settings) => {
      if (active) { setSaved(settings); setDraft(settings); }
    }).catch((caught: unknown) => {
      if (active) setError(errorMessage(caught));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, []);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!draft || saving) return;
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await saveLandingPageSettings(draft);
      setSaved(updated);
      setDraft(updated);
      setMessage("Landing page settings saved.");
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section aria-labelledby="landing-settings-heading" className="mt-6 rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      <h2 id="landing-settings-heading" className="text-xl font-bold">Landing Page Settings</h2>
      <p className="mt-1 text-sm text-slate-600">Choose which public race links appear on the sign-in page. These settings do not change access to the screens.</p>
      {loading && <p role="status" className="mt-4 text-sm">Loading settings…</p>}
      {draft && (
        <form onSubmit={save} className="mt-4">
          <fieldset disabled={saving} className="space-y-3">
            <label className="flex items-center gap-2 text-sm font-semibold">
              <input type="checkbox" checked={draft.show_race_center} onChange={(event) => { setDraft({ ...draft, show_race_center: event.target.checked }); setMessage(null); }} />
              Show Race Center on landing page
            </label>
            <label className="flex items-center gap-2 text-sm font-semibold">
              <input type="checkbox" checked={draft.show_race_draft} onChange={(event) => { setDraft({ ...draft, show_race_draft: event.target.checked }); setMessage(null); }} />
              Show Race Draft on landing page
            </label>
          </fieldset>
          <button type="submit" disabled={saving || (saved?.show_race_center === draft.show_race_center && saved?.show_race_draft === draft.show_race_draft)} className="button mt-4 disabled:cursor-not-allowed disabled:bg-slate-400">
            {saving ? "Saving…" : "Save settings"}
          </button>
        </form>
      )}
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      {message && <p role="status" className="mt-3 text-sm text-emerald-700">{message}</p>}
    </section>
  );
}

function UserCard({ user, onSaved }: { user: EnrolledUser; onSaved: (user: EnrolledUser) => void }) {
  const [expanded, setExpanded] = useState(false);
  const [active, setActive] = useState(user.is_active);
  const [grants, setGrants] = useState<string[]>(user.modules);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const options = grantOptions(user.modules);
  const changed = user.role === "member" && (active !== user.is_active ||
    JSON.stringify(replacementGrants(grants)) !== JSON.stringify(replacementGrants(user.modules)));
  const detailsId = `user-details-${user.id}`;

  async function save(event: FormEvent) {
    event.preventDefault();
    if (user.role !== "member" || !changed || saving) return;
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await updateMemberAccess(user.id, active, replacementGrants(grants));
      onSaved(updated);
      setGrants(updated.modules);
      setActive(updated.is_active);
      setMessage("Access saved.");
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSaving(false);
    }
  }

  return (
    <article className="min-w-0 rounded-lg border border-slate-200 bg-white shadow-sm">
      <h3>
        <button
          type="button"
          aria-expanded={expanded}
          aria-controls={detailsId}
          onClick={() => setExpanded((current) => !current)}
          className="block w-full rounded-lg p-4 text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-950 sm:p-5"
        >
          <span className="flex min-w-0 flex-wrap items-start justify-between gap-3">
            <span className="min-w-0">
              <span className="block break-words text-lg font-bold">{user.display_name || user.email}</span>
              {user.display_name && <span className="block break-all text-sm font-normal text-slate-600">{user.email}</span>}
            </span>
            <span aria-hidden="true" className="shrink-0 text-sm font-semibold text-slate-700">{expanded ? "Collapse ▲" : "Expand ▼"}</span>
          </span>
          <span className="mt-3 flex flex-wrap items-center gap-2 text-xs font-bold">
            <span className="rounded-full bg-slate-100 px-2 py-1">{user.role === "admin" ? "Administrator" : "Member"}</span>
            <span className={`rounded-full px-2 py-1 ${user.is_active ? "bg-emerald-100 text-emerald-800" : "bg-red-100 text-red-800"}`}>{accountStatusLabel(user.is_active)}</span>
            {user.role === "member" && <span className="rounded-full bg-blue-50 px-2 py-1 text-blue-800">{user.modules.length} explicit module grants</span>}
            {changed && <span className="rounded-full bg-amber-100 px-2 py-1 text-amber-900">Unsaved changes</span>}
            {message && !changed && <span className="rounded-full bg-emerald-100 px-2 py-1 text-emerald-800">{message}</span>}
          </span>
          <span className="mt-3 block text-sm font-normal text-slate-600">Last login: {lastLoginLabel(user.last_login_at)}</span>
        </button>
      </h3>
      <div id={detailsId} hidden={!expanded} className="border-t border-slate-200 px-4 pb-4 pt-4 sm:px-5 sm:pb-5">
        <p className="break-all text-xs text-slate-500">Firebase UID: {user.firebase_uid}</p>
        {user.role === "admin" ? (
          <p className="mt-3 text-sm text-slate-600">Implicit access to every private module. Administrator access is managed outside this screen.</p>
        ) : (
          <form onSubmit={save} className="mt-4">
            <fieldset disabled={saving}>
              <label className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                <input type="checkbox" checked={active} onChange={(event) => { setActive(event.target.checked); setError(null); setMessage(null); }} />
                Active account
              </label>
              <fieldset className="mt-5">
                <legend className="text-sm font-bold text-slate-800">Private module grants</legend>
                <p className="mt-1 text-sm text-slate-600">Saving replaces this member’s complete grant set. Clear every box to revoke all grants.</p>
                <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {options.map(({ key, label }) => (
                    <label key={key} className="flex items-center gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-sm">
                      <input
                        type="checkbox"
                        checked={grants.includes(key)}
                        onChange={(event) => { setGrants((current) => event.target.checked
                          ? replacementGrants([...current, key])
                          : current.filter((grant) => grant !== key)); setError(null); setMessage(null); }}
                      />
                      {label}
                    </label>
                  ))}
                </div>
              </fieldset>
            </fieldset>
            {changed && <p className="mt-3 text-sm font-semibold text-amber-900">Unsaved changes</p>}
            {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
            {message && <p role="status" className="mt-3 text-sm font-semibold text-emerald-700">{message}</p>}
            <button type="submit" disabled={!changed || saving} className="mt-4 rounded-md bg-slate-950 px-4 py-2 text-sm font-bold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400">
              {saving ? "Saving…" : "Save access"}
            </button>
          </form>
        )}
      </div>
    </article>
  );
}

export default function UserManagementScreen({ initialTab = "portal" }: { initialTab?: SettingsTab }) {
  const [activeTab, setActiveTab] = useState<SettingsTab>(initialTab);
  const [users, setUsers] = useState<EnrolledUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [firebaseUid, setFirebaseUid] = useState("");
  const [email, setEmail] = useState("");
  const [enrolling, setEnrolling] = useState(false);
  const [enrollError, setEnrollError] = useState<string | null>(null);
  const [enrollMessage, setEnrollMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      setUsers(await listEnrolledUsers());
    } catch (caught) {
      setLoadError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function submitEnrollment(event: FormEvent) {
    event.preventDefault();
    setEnrolling(true);
    setEnrollError(null);
    setEnrollMessage(null);
    try {
      const user = await enrollMember(firebaseUid.trim(), email.trim().toLowerCase());
      setUsers((current) => [...current, user].sort((a, b) => a.email.localeCompare(b.email)));
      setFirebaseUid("");
      setEmail("");
      setEnrollMessage(`${user.email} enrolled with no module grants.`);
    } catch (caught) {
      setEnrollError(errorMessage(caught));
    } finally {
      setEnrolling(false);
    }
  }

  function replaceUser(updated: EnrolledUser) {
    setUsers((current) => current.map((user) => user.id === updated.id ? updated : user));
  }

  function onTabKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    const current = settingsTabs.findIndex((tab) => tab.id === activeTab);
    const next = event.key === "ArrowRight" ? (current + 1) % settingsTabs.length :
      event.key === "ArrowLeft" ? (current + settingsTabs.length - 1) % settingsTabs.length :
        event.key === "Home" ? 0 : event.key === "End" ? settingsTabs.length - 1 : null;
    if (next === null) return;
    event.preventDefault();
    const tab = settingsTabs[next];
    setActiveTab(tab.id);
    document.getElementById(`settings-tab-${tab.id}`)?.focus();
  }

  return (
    <main className="mx-auto max-w-7xl px-4 py-8 text-slate-950">
      <h1 className="text-3xl font-black">Settings</h1>
      <p className="mt-2 max-w-3xl text-sm text-slate-600">Manage portal settings and enrolled members.</p>

      <div role="tablist" aria-label="Settings sections" className="mt-6 flex flex-wrap gap-2 border-b border-slate-300">
        {settingsTabs.map((tab) => (
          <button key={tab.id} id={`settings-tab-${tab.id}`} type="button" role="tab"
            aria-controls={`settings-panel-${tab.id}`} aria-selected={activeTab === tab.id}
            tabIndex={activeTab === tab.id ? 0 : -1} onClick={() => setActiveTab(tab.id)} onKeyDown={onTabKeyDown}
            className={`rounded-t-md px-4 py-2 text-sm font-bold focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 ${activeTab === tab.id ? "border-b-2 border-blue-600 bg-white text-blue-800" : "text-slate-600 hover:bg-slate-200"}`}>
            {tab.label}
          </button>
        ))}
      </div>

      <div id="settings-panel-portal" role="tabpanel" aria-labelledby="settings-tab-portal" hidden={activeTab !== "portal"} tabIndex={0}>
        <PaceToleranceSettingsSection />
        <CodexQuotaAlertSettingsSection />
        <LandingPageSettingsSection />
      </div>

      <div id="settings-panel-users" role="tabpanel" aria-labelledby="settings-tab-users" hidden={activeTab !== "users"} tabIndex={0}>
      <p className="mt-6 max-w-3xl text-sm text-slate-600">Manage enrolled RemiHub members and private module access. Administrators have implicit access and cannot be changed here.</p>

      <section aria-labelledby="enroll-heading" className="mt-6 rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
        <h2 id="enroll-heading" className="text-xl font-bold">Enroll an existing Firebase identity</h2>
        <p className="mt-1 text-sm text-slate-600">Enter the existing Firebase UID and email. Enrollment creates an active member with no module grants; it does not create or invite a Firebase account.</p>
        <form onSubmit={submitEnrollment} className="mt-4 grid gap-3 md:grid-cols-[1fr_1fr_auto] md:items-end">
          <label className="block text-sm font-semibold">Firebase UID
            <input className="input mt-1" value={firebaseUid} onChange={(event) => setFirebaseUid(event.target.value)} maxLength={256} required />
          </label>
          <label className="block text-sm font-semibold">Email
            <input className="input mt-1" type="email" value={email} onChange={(event) => setEmail(event.target.value)} maxLength={320} required />
          </label>
          <button type="submit" disabled={enrolling} className="button disabled:cursor-not-allowed disabled:bg-slate-400">{enrolling ? "Enrolling…" : "Enroll member"}</button>
        </form>
        {enrollError && <p role="alert" className="mt-3 text-sm text-red-700">{enrollError}</p>}
        {enrollMessage && <p role="status" className="mt-3 text-sm text-emerald-700">{enrollMessage}</p>}
      </section>

      <section aria-labelledby="users-heading" className="mt-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="users-heading" className="text-xl font-bold">Enrolled users</h2>
          <button type="button" onClick={() => void load()} disabled={loading} className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-semibold disabled:opacity-50">Refresh</button>
        </div>
        {loading && <p role="status" className="mt-3 text-sm">Loading users…</p>}
        {loadError && <p role="alert" className="mt-3 text-sm text-red-700">{loadError}</p>}
        {!loading && !loadError && users.length === 0 && <p className="mt-3 text-sm">No enrolled users.</p>}
        <div className="mt-3 space-y-4">
          {users.map((user) => <UserCard key={user.id} user={user} onSaved={replaceUser} />)}
        </div>
      </section>
      <p className="mt-6 text-sm text-slate-600">Email and display name are read-only here. Administrators must change them through the existing Firebase administration process. RemiHub synchronizes them from the verified Firebase identity on the user’s next authenticated request.</p>
      </div>
    </main>
  );
}
