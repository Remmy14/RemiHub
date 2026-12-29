import { apiRequest } from "./authenticatedApi";

export type CodexQuotaAlertSettings = { threshold_percent: number };

type SettingsResponse = { success: true; data: CodexQuotaAlertSettings };

export async function loadCodexQuotaAlertSettings(): Promise<CodexQuotaAlertSettings> {
  return (await apiRequest<SettingsResponse>("/auth/codex-quota-alert-settings")).data;
}

export async function saveCodexQuotaAlertSettings(thresholdPercent: number): Promise<CodexQuotaAlertSettings> {
  return (await apiRequest<SettingsResponse>("/auth/codex-quota-alert-settings", {
    method: "PUT",
    body: JSON.stringify({ threshold_percent: thresholdPercent }),
  })).data;
}
