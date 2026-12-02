import { apiRequest } from "./authenticatedApi";

type QuickAccessResponse = { success: true; data: { shortcuts: string[] | null } };

export async function loadQuickAccess(): Promise<string[] | null> {
  const response = await apiRequest<QuickAccessResponse>("/portal/preferences/quick-access", {
    cache: "no-store",
  });
  return response.data.shortcuts;
}

export async function saveQuickAccess(shortcuts: string[]): Promise<string[]> {
  const response = await apiRequest<QuickAccessResponse>("/portal/preferences/quick-access", {
    method: "PUT",
    body: JSON.stringify({ shortcuts }),
  });
  return response.data.shortcuts ?? [];
}
