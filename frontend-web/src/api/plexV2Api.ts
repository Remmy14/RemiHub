import { apiRequest } from "./authenticatedApi";

export type PlexLibrary = "Movies" | "TV" | "Concerts";

export type HistoryWindow =
  "1" | "2" | "6" | "12" | "24" | "all" | "none";

export type Progress = {
  total_files: number;
  finished_files: number;
  bytes_loaded: number | null;
  bytes_total: number | null;
  percent: number | null;
  speed_bytes_per_second: number;
};

export type DownloadFile = {
  id: string;
  package_id: string;
  name: string;
  bytes_loaded: number | null;
  bytes_total: number | null;
  speed_bytes_per_second: number | null;
  eta_seconds: number | null;
  finished: boolean;
  enabled: boolean;
  extraction_successful: boolean;
};

export type DownloadPackage = {
  id: string;
  name: string;
  progress: Progress;
  files: DownloadFile[];
};

export type LiveDownload = {
  available: boolean;
  state: string;
  progress: Progress | null;
  packages?: DownloadPackage[];
};

export type ProcessingProgress = {
  phase: "awaiting_processing" | "processing" | "finalizing" | "error";
  current_file: string | null;
  error: string | null;
  updated_at: string | null;
  stale: boolean;
};

export type Submission = {
  id: string;
  library: PlexLibrary;
  name: string;
  outcome: string;
  job_id: string | null;
  state: string;
  contains_archives: boolean;
  created_at: string;
  completed_at: string | null;
  jd2_removed_at: string | null;
  placed_files: number;
  latest_placement_at?: string | null;
  processing?: ProcessingProgress | null;
  known_download_files: number;
  expected_archive_media: number | null;
  live: LiveDownload | null;
};

export type Placement = {
  id: string;
  submission_id: string | null;
  library: PlexLibrary;
  source_name: string;
  destination_name: string;
  size_bytes: number;
  replaced_existing: boolean;
  reused_existing: boolean;
  recorded_at: string;
};

export type History = {
  id: string;
  submission_id: string | null;
  job_id: string | null;
  package_id: string | null;
  name: string;
  historical_import: boolean;
  archived_at: string;
  removal_confirmed_at: string | null;
};

export type Page<T> = {
  data: T[];
  limit: number;
  offset: number;
  has_more: boolean;
};

export type SubmissionResult = {
  id: string;
  job_id: string | null;
  outcome: string;
};

export const plexV2Api = {
  submissions: (
    state: "active" | "attention" | "completed",
    offset = 0,
    signal?: AbortSignal,
    completedWindow: HistoryWindow = "all",
    includeLive = state === "active",
  ) => {
    const limit = state === "active" ? 10 : 25;

    return apiRequest<Page<Submission>>(
      `/plex/v2/submissions?state=${state}&limit=${limit}&offset=${offset}&include_live=${includeLive}&completed_window=${completedWindow}`,
      { cache: "no-store", signal },
    );
  },

  detail: (id: string, signal?: AbortSignal) =>
    apiRequest<{ data: Submission }>(
      `/plex/v2/submissions/${encodeURIComponent(id)}`,
      { cache: "no-store", signal },
    ),

  placements: (
    offset = 0,
    submissionId?: string,
    signal?: AbortSignal,
  ) =>
    apiRequest<Page<Placement>>(
      `/plex/v2/placements?limit=50&offset=${offset}${
        submissionId
          ? `&submission_id=${encodeURIComponent(submissionId)}`
          : ""
      }`,
      { cache: "no-store", signal },
    ),

  history: (offset = 0, signal?: AbortSignal) =>
    apiRequest<Page<History>>(
      `/plex/v2/history?limit=50&offset=${offset}`,
      { cache: "no-store", signal },
    ),

  submit: (request: {
    name: string;
    library: PlexLibrary;
    urls: string;
    archive_password?: string;
  }) =>
    apiRequest<SubmissionResult>(
      "/plex/v2/submissions",
      {
        method: "POST",
        body: JSON.stringify(request),
      },
    ),
};
