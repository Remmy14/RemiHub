import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";

import AgentScreen from "./AgentScreen";
import { AuthProvider, useAuth } from "./auth/AuthProvider";
import DraftCompanionScreen from "./DraftCompanionScreen";
import DownloadsScreen from "./DownloadsScreen";
import FitnessScreen from "./FitnessScreen";
import FitnessChallengesScreen from "./FitnessChallengesScreen";
import FinanceScreen from "./FinanceScreen";
import HealthScreen from "./HealthScreen";
import RaceScreen from "./RaceScreen";
import RhStorageStatusScreen from "./RhStorageStatusScreen";
import UserManagementScreen from "./UserManagementScreen";

type ModuleEntry = {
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
    name: "Race Day",
    description: "Live Indy 500 pool standings for the family race day view.",
    href: "/race",
    icon: "/module-icons/race-day.svg",
    status: "Public",
    publicModule: true,
  },
  {
    name: "Race Draft",
    description: "Draft companion for pool selection and available drivers.",
    href: "/race/draft",
    icon: "/module-icons/race-draft.svg",
    status: "Public",
    publicModule: true,
  },
  {
    name: "Finance",
    description: "Financial snapshots, history, and account management.",
    href: "/portal/finance",
    icon: "/module-icons/finance.svg",
    status: "Authenticated",
    moduleKey: "finance",
  },
  {
    name: "Plex Monitor",
    description: "Track downloads from submission through Plex processing.",
    href: "/portal/downloads",
    icon: "/module-icons/plex-monitor.svg",
    status: "Authenticated",
    moduleKey: "plex",
  },
  {
    name: "Fitness",
    description: "Scheduled workouts, running, reusable templates, and training plans.",
    href: "/portal/fitness",
    icon: "/module-icons/fitness.svg",
    status: "Authenticated",
    moduleKey: "fitness",
  },
  {
    name: "Fitness Challenges",
    description: "Shared distance goals and activity history.",
    href: "/portal/fitness-challenges",
    icon: "/module-icons/fitness-challenges.svg",
    status: "Authenticated",
    moduleKey: "fitness_challenges",
  },
  {
    name: "RH-Storage",
    description: "Storage pool health and repair status.",
    href: "/storage",
    icon: "/module-icons/rh-storage.svg",
    status: "Authenticated",
    moduleKey: "rh_storage",
  },
  {
    name: "Agent",
    description: "Deployment and agent workflow controls.",
    href: "/agent",
    icon: "/module-icons/agent.svg",
    status: "Authenticated",
    adminOnly: true,
  },
  {
    name: "Health",
    description: "Service health and operational status.",
    href: "/health",
    icon: "/module-icons/health.svg",
    status: "Authenticated",
    adminOnly: true,
  },
  {
    name: "User Management",
    description: "Enroll members and manage private module access.",
    href: "/portal/users",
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
    <main className="flex min-h-screen items-center justify-center bg-slate-100 px-4 py-8 text-slate-950">
      <section className="w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-6">
          <div className="text-sm font-bold uppercase text-blue-600">
            RemiHub
          </div>
          <h1 className="mt-1 text-2xl font-black">Sign in</h1>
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
    </main>
  );
}

function canAccessModule(
  user: ReturnType<typeof useAuth>["user"],
  module: ModuleEntry,
): boolean {
  if (module.publicModule) return true;
  if (!user) return false;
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
  const availableModules = modules.filter((module) => canAccessModule(user, module));

  return (
    <div className="min-h-screen bg-slate-100 text-slate-950">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-4">
          <a className="text-xl font-black" href="/">
            RemiHub
          </a>
          <nav aria-label="RemiHub modules" className="flex flex-wrap gap-2">
            {availableModules.map((module) => (
              <a
                className="rounded-md px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-100"
                href={module.href}
                key={module.name}
              >
                {module.name}
              </a>
            ))}
          </nav>
          <div className="flex items-center gap-3">
            <div className="max-w-[12rem] truncate text-sm text-slate-600">
              {user?.displayName || user?.email}
            </div>
            <button
              className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-bold text-slate-700 hover:bg-slate-50"
              onClick={signOut}
              type="button"
            >
              Sign out
            </button>
          </div>
        </div>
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
  const requestedModule = path.startsWith("/portal/downloads")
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
            : path === "/portal/users" || path.startsWith("/portal/users/")
              ? modules.find((module) => module.name === "User Management")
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

  if (path === "/portal/downloads" || path.startsWith("/portal/downloads/")) {
    return (
      <PortalLayout>
        <DownloadsScreen />
      </PortalLayout>
    );
  }

  if (path === "/portal/users" || path.startsWith("/portal/users/")) {
    return (
      <PortalLayout>
        <UserManagementScreen />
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
    return (
      <PortalLayout>
        <AgentScreen />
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
