import { initializeApp } from "firebase/app";
import {
  getAuth,
  connectAuthEmulator,
  onAuthStateChanged,
  signInWithEmailAndPassword,
  signOut as firebaseSignOut,
} from "firebase/auth";
import type { User } from "firebase/auth";

import { firebaseBrowserConfig } from "../firebase-browser/firebaseBrowserConfig";

export type AuthUser = {
  id: string;
  email: string | null;
  displayName: string | null;
  role: "admin" | "member";
  modules: string[];
};

export type AuthSnapshot = {
  status: "checking" | "authenticated" | "unauthenticated";
  user: AuthUser | null;
  error: string | null;
};

type AuthListener = (snapshot: AuthSnapshot) => void;

const app = initializeApp(firebaseBrowserConfig);
const auth = getAuth(app);

// Emulator wiring is compiled only into the explicitly named isolated QA build.
// Production and ordinary QA builds continue to use their configured Firebase project.
if (import.meta.env.MODE === "qa-emulator") {
  if (firebaseBrowserConfig.projectId !== "demo-remihub-qa-poc") {
    throw new Error("The QA Auth Emulator build requires the demo project ID.");
  }
  connectAuthEmulator(auth, "http://127.0.0.1:9099", { disableWarnings: true });
}

let currentFirebaseUser: User | null = auth.currentUser;
let snapshot: AuthSnapshot = {
  status: "checking",
  user: null,
  error: null,
};
const listeners = new Set<AuthListener>();

function emit(nextSnapshot: AuthSnapshot) {
  snapshot = nextSnapshot;
  listeners.forEach((listener) => listener(snapshot));
}

async function syncAuthenticatedUser(user: User) {
  emit({ status: "checking", user: null, error: null });
  try {
    const identity = await fetchIdentity(user);
    if (currentFirebaseUser !== user) return;
    emit({
      status: "authenticated",
      user: identity,
      error: null,
    });
  } catch (error) {
    if (currentFirebaseUser !== user) return;
    currentFirebaseUser = user;
    emit({
      status: "unauthenticated",
      user: null,
      error: error instanceof Error ? error.message : "Unable to verify RemiHub access.",
    });
  }
}

async function fetchIdentity(user: User): Promise<AuthUser> {
  const token = await user.getIdToken();
  const response = await fetch("/auth/me", {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  const body = await response.json().catch(() => null);
  if (!response.ok || body?.success !== true || !body?.data) {
    const detail = typeof body?.detail === "string" ? body.detail : "Unable to verify RemiHub access.";
    if (response.status === 401 || response.status === 403) {
      markAuthenticationExpired(detail);
    }
    throw new Error(detail);
  }
  const identity = body.data;
  return {
    id: identity.id,
    email: identity.email ?? user.email,
    displayName: identity.display_name ?? user.displayName,
    role: identity.role,
    modules: Array.isArray(identity.modules) ? identity.modules : [],
  };
}

export async function refreshAuthenticatedUser(): Promise<AuthUser> {
  const user = currentFirebaseUser ?? auth.currentUser;
  if (!user) throw new Error("Authentication required.");
  const identity = await fetchIdentity(user);
  if (currentFirebaseUser === user && snapshot.status === "authenticated") {
    emit({ status: "authenticated", user: identity, error: null });
    return identity;
  }
  throw new Error("The authenticated user changed during refresh.");
}

onAuthStateChanged(
  auth,
  (user) => {
    currentFirebaseUser = user;
    if (!user) {
      emit({ status: "unauthenticated", user: null, error: null });
      return;
    }

    void syncAuthenticatedUser(user);
  },
  (error) => {
    currentFirebaseUser = null;
    emit({
      status: "unauthenticated",
      user: null,
      error: error.message,
    });
  },
);

export function subscribeToAuth(listener: AuthListener): () => void {
  listeners.add(listener);
  listener(snapshot);
  return () => listeners.delete(listener);
}

export async function signInWithEmailPassword(email: string, password: string) {
  const credential = await signInWithEmailAndPassword(auth, email, password);
  currentFirebaseUser = credential.user;
  await syncAuthenticatedUser(credential.user);
}

export async function getFirebaseIdToken(): Promise<string> {
  const user = currentFirebaseUser ?? auth.currentUser;
  if (!user) {
    throw new Error("Authentication required.");
  }

  return user.getIdToken();
}

export async function signOut() {
  await firebaseSignOut(auth);
}

export function markAuthenticationExpired(message: string) {
  emit({ status: "unauthenticated", user: null, error: message });
}
