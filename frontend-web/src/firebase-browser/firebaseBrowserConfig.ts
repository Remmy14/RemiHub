import rawConfig from "./firebaseBrowserConfig.json";
import qaConfig from "./firebaseBrowserConfig.qa.json";

export type FirebaseBrowserConfig = {
  apiKey: string;
  authDomain: string;
  projectId: string;
  storageBucket: string;
  messagingSenderId: string;
  appId: string;
};

const requiredKeys = [
  "apiKey",
  "authDomain",
  "projectId",
  "storageBucket",
  "messagingSenderId",
  "appId",
] as const;

export function validateFirebaseBrowserConfig(
  config: Partial<FirebaseBrowserConfig>,
): FirebaseBrowserConfig {
  const missing = requiredKeys.filter((key) => {
    const value = config[key];
    return typeof value !== "string" || value.trim().length === 0;
  });

  if (missing.length > 0) {
    throw new Error(
      `Missing Firebase browser configuration keys: ${missing.join(", ")}`,
    );
  }

  return {
    apiKey: config.apiKey!.trim(),
    authDomain: config.authDomain!.trim(),
    projectId: config.projectId!.trim(),
    storageBucket: config.storageBucket!.trim(),
    messagingSenderId: config.messagingSenderId!.trim(),
    appId: config.appId!.trim(),
  };
}

const defaultConfig = import.meta.env.MODE === "qa" ? qaConfig : rawConfig;
const buildConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY ?? defaultConfig.apiKey,
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN ?? defaultConfig.authDomain,
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID ?? defaultConfig.projectId,
  storageBucket: import.meta.env.VITE_FIREBASE_STORAGE_BUCKET ?? defaultConfig.storageBucket,
  messagingSenderId:
    import.meta.env.VITE_FIREBASE_MESSAGING_SENDER_ID ?? defaultConfig.messagingSenderId,
  appId: import.meta.env.VITE_FIREBASE_APP_ID ?? defaultConfig.appId,
};

export const firebaseBrowserConfig = validateFirebaseBrowserConfig(buildConfig);

if (
  import.meta.env.MODE === "qa" &&
  Object.keys(qaConfig).some((key) =>
    firebaseBrowserConfig[key as keyof FirebaseBrowserConfig] !== qaConfig[key as keyof typeof qaConfig])
) {
  throw new Error("QA builds require the registered QA Firebase configuration.");
}

if (
  import.meta.env.MODE === "qa-emulator" &&
  firebaseBrowserConfig.projectId !== "demo-remihub-qa-poc"
) {
  throw new Error("The isolated Auth Emulator build requires demo-remihub-qa-poc.");
}
