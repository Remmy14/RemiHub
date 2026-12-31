import { useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";

import AgentScreen from "./AgentScreen";
import { CodexHomeCard, SyntheticCodexDetail } from "./CodexHomeCard";
import { canOpenAgent, qaAgentReviewer } from "./agentAccess";
import AdventuresScreen from "./AdventuresScreen";
import { AuthProvider, useAuth } from "./auth/AuthProvider";
import { refreshAuthenticatedUser } from "./auth/firebaseAuth";
import { loadQuickAccess, saveQuickAccess } from "./api/quickAccessApi";
import DraftCompanionScreen from "./DraftCompanionScreen";
import PlexMonitorV2 from "./PlexMonitorV2";
import FitnessScreen from "./FitnessScreen";
import FitnessChallengesScreen from "./FitnessChallengesScreen";
import FinanceScreen from "./FinanceScreen";
import ChristmasScreen from "./ChristmasScreen";
import DrinkTrackerScreen from "./DrinkTrackerScreen";
import HumidorScreen from "./HumidorScreen";
import HealthScreen from "./HealthScreen";
import RaceScreen from "./RaceScreen";
import RhStorageStatusScreen from "./RhStorageStatusScreen";
import { moveShortcut, visibleShortcuts } from "./quickAccess";
import UserManagementScreen from "./UserManagementScreen";

type ModuleEntry = {
  id: string;
  name: string;
  description: string;
  href: string;
  icon: string;
  status: string;
  publicModule?: boolean;
  moduleKey?: string;
  adminOnly?: boolean;
};

const modules: ModuleEntry[] = [
  {
    id: "race_day",
    name: "Race Day",
    description: "Live Indy 500 pool standings for the family race day view.",
    href: "/race",
    icon: "/module-icons/race-day.svg",
    status: "Public",
    publicModule: true,
  },
  {
    id: "race_draft",
    name: "Race Draft",
    description: "Draft companion for pool selection and available drivers.",
    href: "/race/draft",
    icon: "/module-icons/race-draft.svg",
    status: "Public",
    publicModule: true,
  },
  {
    id: "adventures",
    name: "Adventures",
    description: "Plan family getaways and relive the journeys you shared.",
    href: "/portal/adventures",
    icon: "/module-icons/adventures.svg",
    status: "Authenticated",
    moduleKey: "adventures",
  },
  {
    id: "drink_tracker",
    name: "Drink Tracker",
    description: "Record shared drink history and reactions over time.",
    href: "/portal/drink-tracker",
    icon: "/module-icons/drink-tracker.svg",
    status: "Authenticated",
    moduleKey: "drink_tracker",
  },
  {
    id: "humidor",
    name: "Humidor",
    description: "Catalog, store, and remember your cigars.",
    href: "/portal/humidor",
    icon: "/module-icons/humidor.svg",
    status: "Authenticated",
    moduleKey: "humidor",
  },
  {
    id: "christmas",
    name: "Christmas Planner",
    description: "Plan gifts, shopping, and family budgets by Christmas year.",
    href: "/portal/christmas",
    icon: "/module-icons/christmas.svg",
    status: "Authenticated",
    moduleKey: "christmas",
  },
  {
    id: "finance",
    name: "Finance",
    description: "Financial snapshots, history, and account management.",
    href: "/portal/finance",
    icon: "/module-icons/finance.svg",
    status: "Authenticated",
    moduleKey: "finance",
  },
  {
    id: "plex",
    name: "Plex Monitor",
    description: "Track downloads from submission through Plex processing.",
    href: "/portal/downloads",
    icon: "/module-icons/plex-monitor.svg",
    status: "Authenticated",
    moduleKey: "plex",
  },
  {
    id: "fitness",
    name: "Fitness",
    description: "Scheduled workouts, running, reusable templates, and training plans.",
    href: "/portal/fitness",
    icon: "/module-icons/fitness.svg",
    status: "Authenticated",
    moduleKey: "fitness",
  },
  {
    id: "fitness_challenges",
    name: "Fitness Challenges",
    description: "Shared distance goals and activity history.",
    href: "/portal/fitness-challenges",
    icon: "/module-icons/fitness-challenges.svg",
    status: "Authenticated",
    moduleKey: "fitness_challenges",
  },
  {
    id: "rh_storage",
    name: "RH-Storage",
    description: "Storage pool health and repair status.",
    href: "/storage",
    icon: "/module-icons/rh-storage.svg",
    status: "Authenticated",
    moduleKey: "rh_storage",
  },
  {
    id: "agent",
    name: "Agent",
    description: "Deployment and agent workflow controls.",
    href: "/agent",
    icon: "/module-icons/agent.svg",
    status: "Authenticated",
    adminOnly: true,
  },
  {
    id: "health",
    name: "Health",
    description: "Service health and operational status.",
    href: "/health",
    icon: "/module-icons/health.svg",
    status: "Authenticated",
    adminOnly: true,
  },
  {
    id: "user_management",
    name: "Settings",
    description: "Manage portal settings, members, and private module access.",
    href: "/portal/settings",
    icon: "/module-icons/user-management.svg",
    status: "Administrator",
    adminOnly: true,
  },
];

function LoginScreen() {
  const { error, signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const isLandingPage = window.location.pathname === "/";
  const visibility = document.getElementById("landing-page-settings")?.dataset;
  const publicCards = isLandingPage ? modules.filter((module) =>
    (module.id === "race_day" && visibility?.showRaceCenter !== "false") ||
    (module.id === "race_draft" && visibility?.showRaceDraft !== "false"),
  ) : [];

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    setFormError(null);

    try {
      await signIn(email, password);
    } catch (caught) {
      setFormError(
        caught instanceof Error ? caught.message : "Unable to sign in.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="min-h-screen bg-slate-100 px-4 py-10 text-slate-950 sm:py-16">
      <div className="mx-auto max-w-5xl">
        <header className="mb-8 text-center sm:mb-10">
          <div className="text-sm font-bold uppercase tracking-wide text-blue-600">RemiHub</div>
          <h1 className="mt-2 text-3xl font-black sm:text-4xl">Remillard Family Hub</h1>
          <p className="mt-3 text-sm text-slate-600 sm:text-base">{publicCards.length > 0
            ? "Welcome to the family hub. Explore the public race screens or sign in to your RemiHub account."
            : "Welcome to the family hub. Sign in to your RemiHub account."}</p>
        </header>
        <div className={publicCards.length > 0 ? "grid items-start gap-5 md:grid-cols-2" : "mx-auto max-w-sm"}>
      <section aria-labelledby="sign-in-heading" className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-6">
          <h2 id="sign-in-heading" className="text-2xl font-black">Sign in</h2>
          <p className="mt-2 text-sm text-slate-600">
            Use your RemiHub Firebase account to access private portal modules.
          </p>
        </div>

        {(formError || error) && (
          <div className="mb-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm font-semibold text-red-700">
            {formError || error}
          </div>
        )}

        <form className="space-y-4" onSubmit={submit}>
          <label className="block">
            <span className="text-sm font-semibold text-slate-700">Email</span>
            <input
              autoComplete="email"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-base outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
              onChange={(event) => setEmail(event.target.value)}
              required
              type="email"
              value={email}
            />
          </label>

          <label className="block">
            <span className="text-sm font-semibold text-slate-700">
              Password
            </span>
            <input
              autoComplete="current-password"
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-base outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
              onChange={(event) => setPassword(event.target.value)}
              required
              type="password"
              value={password}
            />
          </label>

          <button
            className="w-full rounded-md bg-slate-950 px-4 py-2.5 text-sm font-bold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
            disabled={submitting}
            type="submit"
          >
            {submitting ? "Signing in..." : "Sign in"}
          </button>
        </form>
      </section>
          {publicCards.length > 0 && (
            <section aria-label="Public race screens" className="grid gap-5">
              {publicCards.map((module) => (
                <a className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm transition hover:border-blue-300 hover:shadow focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600" href={module.href} key={module.id}>
                  <div className="flex items-center gap-3">
                    <img alt="" className="h-10 w-10 rounded-lg" height="40" src={module.icon} width="40" />
                    <h2 className="text-xl font-black">{module.id === "race_day" ? "Race Center" : "Race Draft"}</h2>
                  </div>
                  <p className="mt-3 text-sm leading-6 text-slate-600">{module.description}</p>
                  <span className="mt-4 inline-block text-sm font-bold text-blue-700">Open public screen →</span>
                </a>
              ))}
            </section>
          )}
        </div>
      </div>
    </main>
  );
}

function canAccessModule(
  user: ReturnType<typeof useAuth>["user"],
  module: ModuleEntry,
): boolean {
  if (module.publicModule) return true;
  if (!user) return false;
  if (module.id === "agent") return canOpenAgent(user, import.meta.env.MODE);
  if (user.role === "admin" || user.modules.includes("*")) return true;
  if (module.adminOnly) return false;
  return Boolean(module.moduleKey && user.modules.includes(module.moduleKey));
}

function AuthenticatedRoute({ children }: { children: ReactNode }) {
  const { status } = useAuth();

  if (status === "checking") {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-100 text-sm font-semibold text-slate-600">
        Checking RemiHub session...
      </main>
    );
  }

  if (status === "unauthenticated") {
    return <LoginScreen />;
  }

  return <>{children}</>;
}

function PortalLayout({ children }: { children: ReactNode }) {
  const { signOut, user } = useAuth();
  const [savedShortcuts, setSavedShortcuts] = useState<string[] | null>(null);
  const [preferenceError, setPreferenceError] = useState<string | null>(null);
  const [preferenceUnavailable, setPreferenceUnavailable] = useState(false);
  const [preferenceLoading, setPreferenceLoading] = useState(true);
  const [accessFresh, setAccessFresh] = useState(true);
  const [openMenu, setOpenMenu] = useState<"modules" | "account" | "edit" | null>(null);
  const [draftShortcuts, setDraftShortcuts] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const headerRef = useRef<HTMLElement>(null);

  useEffect(() => {
    let active = true;
    setPreferenceLoading(true);
    loadQuickAccess()
      .then((shortcuts) => { if (active) { setSavedShortcuts(shortcuts); setPreferenceUnavailable(false); setPreferenceError(null); } })
      .catch(() => { if (active) { setPreferenceUnavailable(true); setPreferenceError("Quick Access could not be loaded."); } })
      .finally(() => { if (active) setPreferenceLoading(false); });
    return () => { active = false; };
  }, [user?.id]);

  useEffect(() => {
    const onFocus = () => {
      setAccessFresh(false);
      setOpenMenu(null);
      void refreshAuthenticatedUser()
        .then(() => setAccessFresh(true))
        .catch(() => setAccessFresh(false));
    };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);

  useEffect(() => {
    const onPointerDown = (event: PointerEvent) => {
      if (!headerRef.current?.contains(event.target as Node)) setOpenMenu(null);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpenMenu(null);
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  const availableModules = modules.filter((module) =>
    module.publicModule || (accessFresh && canAccessModule(user, module))
  );
  const sortedModules = [...availableModules].sort((a, b) => a.name.localeCompare(b.name));
  const quickModules = preferenceLoading ? [] : visibleShortcuts(availableModules, savedShortcuts);
  const draftModules = visibleShortcuts(availableModules, draftShortcuts);

  const openModules = async () => {
    if (openMenu === "modules") { setOpenMenu(null); return; }
    setAccessFresh(false);
    try {
      await refreshAuthenticatedUser();
      setAccessFresh(true);
      setPreferenceError(null);
      setOpenMenu("modules");
    } catch {
      setPreferenceError("Unable to refresh module access. Try again.");
    }
  };

  const openEditor = async () => {
    if (openMenu === "edit") { setOpenMenu(null); return; }
    setAccessFresh(false);
    try {
      const refreshedUser = await refreshAuthenticatedUser();
      setAccessFresh(true);
      setPreferenceError(null);
      setDraftShortcuts(visibleShortcuts(
        modules.filter((module) => canAccessModule(refreshedUser, module)),
        savedShortcuts,
      ).map((module) => module.id));
      setOpenMenu("edit");
    } catch {
      setPreferenceError("Unable to refresh module access. Try again.");
    }
  };

  const saveEditor = async () => {
    setSaving(true);
    setPreferenceError(null);
    try {
      const allowedIds = new Set(availableModules.map((module) => module.id));
      const shortcuts = await saveQuickAccess(draftShortcuts.filter((id) => allowedIds.has(id)));
      setSavedShortcuts(shortcuts);
      setOpenMenu(null);
    } catch {
      setPreferenceError("Quick Access could not be saved. Try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-100 text-slate-950">
      <header ref={headerRef} className="relative z-40 border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center gap-1 px-2 py-3 sm:gap-4 sm:px-4">
          <a className="shrink-0 text-base font-black sm:text-xl" href="/">
            RemiHub
          </a>
          <div className="relative shrink-0">
            <button aria-label="All Modules" aria-expanded={openMenu === "modules"} aria-haspopup="true"
              className="rounded-md border border-slate-300 px-2 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 sm:px-3"
              onClick={() => void openModules()} type="button"><span className="sm:hidden">Modules</span><span className="hidden sm:inline">All Modules</span> ▾</button>
            {openMenu === "modules" && (
              <nav aria-label="All Modules" className="absolute left-0 top-full mt-2 max-h-[70vh] w-56 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-lg border border-slate-200 bg-white p-1 shadow-lg">
                {sortedModules.map((module) => (
                  <a className="block rounded-md px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-100 focus:bg-slate-100"
                    href={module.href} key={module.id}>{module.name}</a>
                ))}
              </nav>
            )}
          </div>
          <nav aria-label="Quick Access" className="hidden min-w-0 flex-1 items-center gap-1 overflow-x-auto whitespace-nowrap md:flex">
            {quickModules.map((module) => (
              <a className="shrink-0 rounded-md px-2 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-100"
                href={module.href} key={module.id}>{module.name}</a>
            ))}
          </nav>
          <div className="relative ml-auto shrink-0">
            <button aria-expanded={openMenu === "edit"} aria-haspopup="true"
              className="rounded-md px-2 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-100"
              disabled={preferenceLoading || preferenceUnavailable}
              onClick={() => void openEditor()} type="button"><span className="sm:hidden">Edit</span><span className="hidden sm:inline">Edit shortcuts</span></button>
            {openMenu === "edit" && (
              <section aria-label="Edit Quick Access" className="fixed left-2 right-2 top-14 max-h-[75vh] overflow-y-auto rounded-lg border border-slate-200 bg-white p-4 shadow-lg sm:absolute sm:left-auto sm:right-0 sm:top-full sm:mt-2 sm:w-80">
                <h2 className="text-sm font-black">Quick Access</h2>
                <p className="mt-1 text-xs text-slate-600">Choose up to six modules. Use arrows to change their order.</p>
                <ul className="mt-3 space-y-1">
                  {draftModules.map((module, index) => (
                    <li className="flex items-center gap-1 text-sm" key={module.id}>
                      <span className="min-w-0 flex-1 truncate">{module.name}</span>
                      <button aria-label={`Move ${module.name} up`} className="rounded px-2 py-1 hover:bg-slate-100 disabled:text-slate-300"
                        disabled={index === 0} onClick={() => setDraftShortcuts(moveShortcut(draftShortcuts, index, -1))} type="button">↑</button>
                      <button aria-label={`Move ${module.name} down`} className="rounded px-2 py-1 hover:bg-slate-100 disabled:text-slate-300"
                        disabled={index === draftModules.length - 1} onClick={() => setDraftShortcuts(moveShortcut(draftShortcuts, index, 1))} type="button">↓</button>
                      <button aria-label={`Remove ${module.name}`} className="rounded px-2 py-1 text-red-700 hover:bg-red-50"
                        onClick={() => setDraftShortcuts(draftShortcuts.filter((id) => id !== module.id))} type="button">×</button>
                    </li>
                  ))}
                </ul>
                <label className="mt-3 block text-xs font-semibold text-slate-700" htmlFor="quick-access-add">Add module</label>
                <select id="quick-access-add" className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-2 text-sm"
                  disabled={draftShortcuts.length >= 6} value=""
                  onChange={(event) => { if (event.target.value) setDraftShortcuts([...draftShortcuts, event.target.value]); }}>
                  <option value="">Select a module...</option>
                  {sortedModules.filter((module) => !draftShortcuts.includes(module.id)).map((module) => (
                    <option key={module.id} value={module.id}>{module.name}</option>
                  ))}
                </select>
                <div className="mt-4 flex justify-end gap-2">
                  <button className="rounded-md px-3 py-2 text-sm font-semibold hover:bg-slate-100" onClick={() => setOpenMenu(null)} type="button">Cancel</button>
                  <button className="rounded-md bg-slate-950 px-3 py-2 text-sm font-bold text-white disabled:bg-slate-400"
                    disabled={saving} onClick={() => void saveEditor()} type="button">{saving ? "Saving..." : "Save"}</button>
                </div>
              </section>
            )}
          </div>
          <div className="relative shrink-0">
            <button aria-expanded={openMenu === "account"} aria-haspopup="true" aria-label="Account menu"
              className="max-w-28 truncate rounded-md border border-slate-300 px-2 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 sm:max-w-40 sm:px-3"
              onClick={() => setOpenMenu(openMenu === "account" ? null : "account")} type="button">
              <span className="sm:hidden">Account</span><span className="hidden sm:inline">{user?.displayName || user?.email || "Account"}</span> ▾
            </button>
            {openMenu === "account" && (
              <div className="absolute right-0 top-full mt-2 w-56 max-w-[calc(100vw-2rem)] rounded-lg border border-slate-200 bg-white p-2 shadow-lg">
                <div className="break-words border-b border-slate-100 px-2 py-2 text-sm text-slate-600">
                  <div className="font-bold text-slate-900">{user?.displayName || user?.email}</div>
                  {user?.displayName && <div>{user.email}</div>}
                </div>
                <button className="mt-1 w-full rounded-md px-2 py-2 text-left text-sm font-semibold hover:bg-slate-100"
                  onClick={signOut} type="button">Sign out</button>
              </div>
            )}
          </div>
        </div>
        <div className="mx-auto flex max-w-7xl items-center gap-2 px-2 pb-2 sm:px-4 md:hidden">
          <nav aria-label="Quick Access" className="flex min-w-0 flex-1 gap-1 overflow-x-auto whitespace-nowrap">
            {quickModules.map((module) => (
              <a className="shrink-0 rounded-md px-2 py-1 text-sm font-semibold text-slate-700 hover:bg-slate-100"
                href={module.href} key={module.id}>{module.name}</a>
            ))}
          </nav>
        </div>
        {preferenceError && (
          <div role="status" className="mx-auto max-w-7xl px-4 pb-2 text-xs text-red-700">
            {preferenceError}
          </div>
        )}
      </header>

      {children}
    </div>
  );
}

function PortalHome() {
  const { user } = useAuth();
  const availableModules = modules.filter((module) => canAccessModule(user, module));
  return (
    <PortalLayout>
      <main className="mx-auto max-w-7xl px-4 py-8">
        <div className="mb-6">
          <h1 className="text-3xl font-black">RemiHub Portal</h1>
          <p className="mt-2 max-w-2xl text-sm text-slate-600">
            Central access for RemiHub modules and operations.
          </p>
        </div>

        <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {user?.role === "admin" && <CodexHomeCard />}
          {availableModules.map((module) => (
            <a
              className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm transition hover:border-blue-300 hover:shadow"
              href={module.href}
              key={module.name}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 items-center gap-3">
                  <img
                    alt=""
                    className="h-10 w-10 shrink-0 rounded-lg"
                    height="40"
                    src={module.icon}
                    width="40"
                  />
                  <h2 className="text-lg font-black">{module.name}</h2>
                </div>
                <span className="shrink-0 rounded-full bg-slate-100 px-2 py-1 text-xs font-bold text-slate-600">
                  {module.status}
                </span>
              </div>
              <p className="mt-3 text-sm leading-6 text-slate-600">
                {module.description}
              </p>
              {module.publicModule && (
                <div className="mt-4 text-xs font-bold uppercase text-blue-600">
                  Opens public experience
                </div>
              )}
            </a>
          ))}
        </section>
      </main>
    </PortalLayout>
  );
}

function PrivateApp() {
  const path = window.location.pathname;
  const { user } = useAuth();
  const requestedModule = path.startsWith("/portal/adventures")
    ? modules.find((module) => module.moduleKey === "adventures")
    : path.startsWith("/portal/drink-tracker")
    ? modules.find((module) => module.moduleKey === "drink_tracker")
    : path.startsWith("/portal/humidor")
    ? modules.find((module) => module.moduleKey === "humidor")
    : path.startsWith("/portal/christmas")
    ? modules.find((module) => module.moduleKey === "christmas")
    : path.startsWith("/portal/downloads")
    ? modules.find((module) => module.moduleKey === "plex")
    : path.startsWith("/portal/finance")
      ? modules.find((module) => module.moduleKey === "finance")
      : path.startsWith("/portal/fitness-challenges")
        ? modules.find((module) => module.moduleKey === "fitness_challenges")
      : path.startsWith("/portal/fitness")
        ? modules.find((module) => module.moduleKey === "fitness")
        : path.startsWith("/storage")
          ? modules.find((module) => module.moduleKey === "rh_storage")
          : path.startsWith("/agent")
            ? modules.find((module) => module.name === "Agent")
            : path.startsWith("/health")
              ? modules.find((module) => module.name === "Health")
            : path === "/portal/settings" || path.startsWith("/portal/settings/") ||
              path === "/portal/users" || path.startsWith("/portal/users/")
              ? modules.find((module) => module.id === "user_management")
              : undefined;

  if (requestedModule && !canAccessModule(user, requestedModule)) {
    return (
      <PortalLayout>
        <main className="mx-auto max-w-7xl px-4 py-8">
          <h1 className="text-2xl font-black">Access denied</h1>
          <p className="mt-2 text-sm text-slate-600">
            This account cannot access {requestedModule.name}.
          </p>
        </main>
      </PortalLayout>
    );
  }

  if (path === "/portal/adventures" || path.startsWith("/portal/adventures/")) {
    return <PortalLayout><AdventuresScreen /></PortalLayout>;
  }

  if (path === "/portal/drink-tracker" || path.startsWith("/portal/drink-tracker/")) {
    return <PortalLayout><DrinkTrackerScreen /></PortalLayout>;
  }

  if (path === "/portal/humidor" || path.startsWith("/portal/humidor/")) {
    return <PortalLayout><HumidorScreen /></PortalLayout>;
  }

  if (path === "/portal/christmas" || path.startsWith("/portal/christmas/")) {
    return <PortalLayout><ChristmasScreen /></PortalLayout>;
  }

  if (path === "/portal/downloads" || path.startsWith("/portal/downloads/")) {
    return (
      <PortalLayout>
        <PlexMonitorV2 />
      </PortalLayout>
    );
  }

  if (path === "/portal/settings" || path.startsWith("/portal/settings/") ||
      path === "/portal/users" || path.startsWith("/portal/users/")) {
    return (
      <PortalLayout>
        <UserManagementScreen initialTab={path === "/portal/users" || path.startsWith("/portal/users/") ? "users" : "portal"} />
      </PortalLayout>
    );
  }

  if (path === "/portal/finance" || path.startsWith("/portal/finance/")) {
    return (
      <PortalLayout>
        <FinanceScreen />
      </PortalLayout>
    );
  }

  if (path.startsWith("/storage")) {
    return (
      <PortalLayout>
        <RhStorageStatusScreen />
      </PortalLayout>
    );
  }

  if (path.startsWith("/agent")) {
    if (user?.role === "admin" && qaAgentReviewer(user, import.meta.env.MODE) &&
        new URLSearchParams(window.location.search).get("tab") === "usage") {
      return <PortalLayout><SyntheticCodexDetail /></PortalLayout>;
    }
    return (
      <PortalLayout>
        <AgentScreen readOnly={qaAgentReviewer(user, import.meta.env.MODE)} />
      </PortalLayout>
    );
  }

  if (path.startsWith("/health")) {
    return (
      <PortalLayout>
        <HealthScreen />
      </PortalLayout>
    );
  }

  if (path.startsWith("/portal/fitness-challenges")) {
    return <PortalLayout><FitnessChallengesScreen /></PortalLayout>;
  }

  if (path.startsWith("/portal/fitness")) {
    return (
      <PortalLayout>
        <FitnessScreen />
      </PortalLayout>
    );
  }

  return <PortalHome />;
}

function AppRoutes() {
  const path = window.location.pathname;

  useEffect(() => {
    const favicon = document.getElementById("app-favicon") as HTMLLinkElement | null;
    if (!favicon) return;

    if (path === "/race" || path.startsWith("/race/")) {
      favicon.href = "/favicon.png";
      favicon.type = "image/png";
    } else {
      favicon.href = "/remihub-favicon.svg";
      favicon.type = "image/svg+xml";
    }
  }, [path]);

  if (path.startsWith("/race/draft")) {
    return <DraftCompanionScreen />;
  }

  if (path.startsWith("/race")) {
    return <RaceScreen />;
  }

  return (
    <AuthenticatedRoute>
      <PrivateApp />
    </AuthenticatedRoute>
  );
}

function App() {
  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  );
}

export default App;
