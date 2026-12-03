import { apiRequest } from "./authenticatedApi";

export type LandingPageSettings = {
  show_race_center: boolean;
  show_race_draft: boolean;
};

type SettingsResponse = { success: true; data: LandingPageSettings };

export async function loadLandingPageSettings(): Promise<LandingPageSettings> {
  return (await apiRequest<SettingsResponse>("/auth/landing-page-settings")).data;
}

export async function saveLandingPageSettings(settings: LandingPageSettings): Promise<LandingPageSettings> {
  return (await apiRequest<SettingsResponse>("/auth/landing-page-settings", {
    method: "PUT",
    body: JSON.stringify(settings),
  })).data;
}
