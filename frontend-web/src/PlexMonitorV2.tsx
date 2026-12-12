import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";

import { plexV2Api } from "./api/plexV2Api";
import type {
  DownloadFile,
  DownloadPackage,
  History,
  HistoryWindow,
  LiveDownload,
  Page,
  Placement,
  PlexLibrary,
  Progress,
  Submission,
} from "./api/plexV2Api";

const POLL_MS = 5000;
const JD2_POLL_MS = 30000;

const HISTORY_WINDOW_KEY = "remihub.plex.completedWindow";

const historyWindows: {
  value: HistoryWindow;
  label: string;
}[] = [
  { value: "1", label: "Last hour" },
  { value: "2", label: "Last 2 hours" },
  { value: "6", label: "Last 6 hours" },
  { value: "12", label: "Last 12 hours" },
  { value: "24", label: "Last 24 hours" },
  { value: "all", label: "All history" },
  { value: "none", label: "Hide completed" },
];

function storedHistoryWindow(): HistoryWindow {
  try {
    const value = window.localStorage.getItem(
      HISTORY_WINDOW_KEY,
    );

    if (historyWindows.some(option => option.value === value))
      return value as HistoryWindow;
  } catch {
    // Storage may be unavailable.
  }

  return "12";
}

function EmptySection({ message }: { message: string }) {
  return (
    <p className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm text-slate-500">
      {message}
    </p>
  );
}

const panel =
  "rounded-xl border border-slate-200 bg-white p-4 shadow-sm";

const button =
  "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 disabled:opacity-50";

const statusStyle: Record<string, string> = {
  active: "bg-blue-50 text-blue-800 ring-blue-200",
  checking: "bg-slate-50 text-slate-700 ring-slate-200",
  discovering: "bg-blue-50 text-blue-800 ring-blue-200",
  downloading: "bg-blue-50 text-blue-800 ring-blue-200",
  extraction_active: "bg-violet-50 text-violet-800 ring-violet-200",
  awaiting_extraction: "bg-violet-50 text-violet-800 ring-violet-200",
  awaiting_worker: "bg-indigo-50 text-indigo-800 ring-indigo-200",
  awaiting_processing: "bg-indigo-50 text-indigo-800 ring-indigo-200",
  processing: "bg-indigo-50 text-indigo-800 ring-indigo-200",
  finalizing: "bg-violet-50 text-violet-800 ring-violet-200",
  processing_error: "bg-red-50 text-red-800 ring-red-200",
  processing_stale: "bg-amber-50 text-amber-900 ring-amber-200",
  evidence_unavailable: "bg-amber-50 text-amber-900 ring-amber-200",
  detail_unavailable: "bg-amber-50 text-amber-900 ring-amber-200",
  attention_required: "bg-amber-50 text-amber-900 ring-amber-200",
  completed: "bg-emerald-50 text-emerald-800 ring-emerald-200",
};

const labels: Record<string, string> = {
  active: "Active",
  checking: "Loading details",
  discovering: "Discovering links",
  downloading: "Downloading",
  extraction_active: "Extraction in progress",
  awaiting_extraction: "Awaiting extraction",
  awaiting_worker: "Awaiting media processor",
  awaiting_processing: "Awaiting media processor",
  processing: "Processing media",
  finalizing: "Finalizing",
  processing_error: "Processing error",
  processing_stale: "Processing status unconfirmed",
  evidence_unavailable: "JD2 status unavailable",
  detail_unavailable: "Details unavailable",
  attention_required: "Attention required",
  completed: "Completed",
};

function safeText(value: string | null | undefined) {
  return (value || "")
    .replace(/\b(?:https?|ftp):\/\/\S+|magnet:\?\S+/gi, "[link hidden]")
    .replace(/\b(?:password|token|secret|apikey|api_key)\s*[:=]\s*\S+/gi, "[sensitive detail hidden]");
}

function dateText(value: string | null) {
  if (!value) return "Unknown";

  const date = new Date(value);

  return Number.isFinite(date.getTime())
    ? date.toLocaleString()
    : "Unknown";
}

function placementTimeText(value: string | null) {
  if (!value) return "Unknown";
  const date = new Date(value);
  return Number.isFinite(date.getTime())
    ? date.toLocaleString(undefined, {
        year: "numeric", month: "short", day: "numeric",
        hour: "numeric", minute: "2-digit", second: "2-digit",
      })
    : "Unknown";
}

function displayStatus(item: Submission) {
  if (item.completed_at) return "completed";
  if (item.outcome !== "succeeded") return "attention_required";
  const phase = item.processing?.phase;
  if (phase === "error") return "processing_error";
  if (item.processing?.stale && (phase === "processing" || phase === "finalizing"))
    return "processing_stale";
  if (phase === "processing" || phase === "finalizing") return phase;
  const live = item.live?.state || item.state;
  return live === "awaiting_worker" ? "awaiting_processing" : live;
}

function sizeText(value: number | null) {
  if (value === null || !Number.isFinite(value) || value < 0)
    return "Unknown";

  if (value === 0) return "0 B";

  const unit = Math.min(
    Math.floor(Math.log(value) / Math.log(1024)),
    4,
  );

  return `${(value / 1024 ** unit).toFixed(unit ? 1 : 0)} ${
    ["B", "KiB", "MiB", "GiB", "TiB"][unit]
  }`;
}

function etaText(seconds: number | null) {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) return null;
  if (seconds < 60) return "Less than 1 min remaining";
  const minutes = Math.ceil(seconds / 60);
  if (minutes < 60) return `${minutes} min remaining`;
  const hours = Math.floor(minutes / 60);
  return `${hours} hr ${minutes % 60} min remaining`;
}

function filePercent(file: DownloadFile) {
  if (
    file.bytes_loaded === null ||
    file.bytes_total === null ||
    file.bytes_total <= 0
  ) return null;

  return Math.min(
    100,
    Math.max(0, file.bytes_loaded / file.bytes_total * 100),
  );
}

function ProgressBar({
  value,
  loaded,
  total,
  label = "Download progress",
}: {
  value: number | null;
  loaded: number | null;
  total: number | null;
  label?: string;
}) {
  const percent =
    value !== null && Number.isFinite(value)
      ? Math.min(100, Math.max(0, value))
      : null;

  return (
    <div className="space-y-1">
      <div className="flex flex-wrap justify-between gap-2 text-xs text-slate-600">
        <span>Downloaded: {loaded === null && total === null ? "size unknown" : `${sizeText(loaded)} / ${sizeText(total)}`}</span>
        <span>
          {percent === null ? "Download progress unknown" : `${percent.toFixed(1)}% downloaded`}
        </span>
      </div>

      <div
        className={`h-2 overflow-hidden rounded-full ${percent === null ? "bg-slate-100 ring-1 ring-inset ring-slate-300" : "bg-slate-200"}`}
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent ?? undefined}
        aria-valuetext={percent === null ? "Download progress unknown" : undefined}
      >
        {percent !== null && (
          <div
            className="h-full rounded-full bg-blue-600"
            style={{ width: `${percent}%` }}
          />
        )}
      </div>
    </div>
  );
}

function DownloadProgress({ progress }: { progress: Progress }) {
  return (
    <div className="space-y-2">
      <ProgressBar
        value={progress.percent}
        loaded={progress.bytes_loaded}
        total={progress.bytes_total}
      />

      <div className="flex flex-wrap justify-between gap-2 text-xs text-slate-600">
        <span>
          {progress.finished_files} / {progress.total_files} downloads finished
        </span>
        {progress.speed_bytes_per_second > 0 && (
          <span>{sizeText(progress.speed_bytes_per_second)}/s</span>
        )}
      </div>
    </div>
  );
}

function PackageCard({ item }: { item: DownloadPackage }) {
  return (
    <details className="min-w-0 rounded-lg border border-slate-200 bg-white p-3">
      <summary className="cursor-pointer break-all text-sm font-semibold text-slate-800">
        {safeText(item.name)}
        <span className="ml-2 text-xs font-normal text-slate-500">
          {item.files.length} files · {item.progress.finished_files} finished
        </span>
      </summary>

      <div className="mt-3 space-y-3 border-t border-slate-100 pt-3">
        <DownloadProgress progress={item.progress} />

        {item.files.map(file => (
          <div key={file.id} className="min-w-0 rounded-lg bg-slate-50 p-3">
            <div className="break-all text-sm font-medium">
              {safeText(file.name)}
            </div>

            <div className="mb-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600">
              <span>{file.extraction_successful
                ? "Extraction successful"
                : file.finished
                  ? "Download finished"
                  : !file.enabled
                    ? "Disabled"
                    : (file.speed_bytes_per_second || 0) > 0
                      ? "Downloading"
                      : "Waiting"}</span>
              {!file.finished && (file.speed_bytes_per_second || 0) > 0 && (
                <span>{sizeText(file.speed_bytes_per_second)}/s</span>
              )}
              {!file.finished && file.enabled && (file.speed_bytes_per_second || 0) > 0 && etaText(file.eta_seconds) && (
                <span>{etaText(file.eta_seconds)}</span>
              )}
            </div>

            <ProgressBar
              label={`Download progress for ${safeText(file.name)}`}
              value={filePercent(file)}
              loaded={file.bytes_loaded}
              total={file.bytes_total}
            />
          </div>
        ))}
      </div>
    </details>
  );
}

function PlacementRow({ item }: { item: Placement }) {
  return (
    <div className="min-w-0 border-t border-slate-100 py-2">
      <div className="break-all text-sm font-medium">
        {safeText(item.destination_name)}
      </div>
      <div className="text-xs text-slate-500">
        {item.library} · {sizeText(item.size_bytes)}
        {" · Placed "}{placementTimeText(item.recorded_at)}
        {item.replaced_existing && " · Replaced previous copy"}
        {item.reused_existing && " · Existing publication recovered"}
      </div>
    </div>
  );
}

function SubmissionDetails({ item, onDetail }: {
  item: Submission;
  onDetail: (detail: Submission | null, unavailable: boolean) => void;
}) {
  const [detail, setDetail] = useState<Submission | null>(null);
  const [placements, setPlacements] =
    useState<Page<Placement> | null>(null);

  const [offset, setOffset] = useState(0);
  const [error, setError] = useState(false);
  const [detailError, setDetailError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;

    setPlacements(null);
    setError(false);

    async function load() {
      if (document.hidden) {
        timer = setTimeout(load, POLL_MS);
        return;
      }
      try {
        const files = await plexV2Api.placements(offset, item.id, controller.signal);

        if (controller.signal.aborted) return;

        setPlacements(files);
        setError(false);
      } catch {
        if (!controller.signal.aborted) setError(true);
      } finally {
        if (!controller.signal.aborted)
          timer = setTimeout(load, POLL_MS);
      }
    }

    void load();

    const onVisible = () => {
      if (!document.hidden) {
        clearTimeout(timer);
        void load();
      }
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [item.id, offset]);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let loading = false;
    setDetail(null);
    setDetailError(false);
    onDetail(null, false);
    async function load() {
      if (loading) return;
      if (document.hidden) {
        timer = setTimeout(load, JD2_POLL_MS);
        return;
      }
      loading = true;
      try {
        const response = await plexV2Api.detail(item.id, controller.signal);
        if (!controller.signal.aborted) {
          setDetail(response.data);
          onDetail(response.data, false);
          setDetailError(false);
        }
      } catch {
        if (!controller.signal.aborted) {
          setDetail(null);
          onDetail(null, true);
          setDetailError(true);
        }
      } finally {
        loading = false;
        if (!controller.signal.aborted) timer = setTimeout(load, JD2_POLL_MS);
      }
    }
    void load();
    const onVisible = () => {
      if (!document.hidden) {
        clearTimeout(timer);
        if (!loading) {
          setDetail(null);
          setDetailError(false);
          onDetail(null, false);
          void load();
        }
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [item.id, onDetail]);

  return (
    <div className="mt-3 min-w-0 space-y-3 border-t border-slate-200 bg-slate-50/70 pt-3">
      {error && (
        <p role="alert" className="text-sm text-red-700">
          Placed media details are unavailable. Previously displayed placements may be stale.
        </p>
      )}

      {detailError && (
        <p role="alert" className="text-sm text-red-700">
          Current download progress is unavailable.
        </p>
      )}

      {!detail && !detailError && (
        <p className="text-sm text-slate-500">Loading details…</p>
      )}

      {detail?.live && !detail.live.available && (
        <p className="text-sm text-amber-700">
          JD2 inventory could not be verified.
        </p>
      )}

      {detail?.live?.packages?.map(pkg => (
        <PackageCard key={pkg.id} item={pkg} />
      ))}

      <h4 className="border-t border-slate-200 pt-3 text-sm font-semibold">Placed media</h4>

      {placements?.data.map(file => (
        <PlacementRow key={file.id} item={file} />
      ))}

      {placements?.data.length === 0 && (
        <p className="text-sm text-slate-500">
          No recorded placements yet.
        </p>
      )}

      {placements && (
        <Pagination
          page={placements}
          onChange={setOffset}
        />
      )}
    </div>
  );
}

function SubmissionCard({ item }: { item: Submission }) {
  const [expanded, setExpanded] = useState(false);
  const [expandedDetail, setExpandedDetail] = useState<Submission | null>(null);
  const [expandedDetailUnavailable, setExpandedDetailUnavailable] = useState(false);
  const onDetail = useCallback((detail: Submission | null, unavailable: boolean) => {
    setExpandedDetail(detail);
    setExpandedDetailUnavailable(unavailable);
  }, []);
  const progress = expanded ? expandedDetail?.live?.progress : item.live?.progress;
  const status = !expanded
    ? displayStatus(item)
    : expandedDetail
      ? expandedDetail.live?.available === false
        ? "evidence_unavailable"
        : displayStatus(expandedDetail)
      : expandedDetailUnavailable ? "detail_unavailable" : "checking";
  const displayItem = expanded ? expandedDetail : item;
  const statusLabel = labels[status] || "Status unavailable";
  const shownFiles = progress
    ? progress.total_files
    : (expandedDetail?.known_download_files ?? item.known_download_files);

  return (
    <article className={`${panel} min-w-0 overflow-hidden ${status === "attention_required" || status === "evidence_unavailable" || status === "detail_unavailable" || status === "processing_error" ? "border-l-4 border-l-amber-400" : ""}`}>
      <button
        type="button"
        className="flex w-full min-w-0 flex-wrap items-start gap-3 text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 sm:flex-nowrap"
        aria-expanded={expanded}
        onClick={() => {
          setExpanded(value => !value);
          setExpandedDetail(null);
          setExpandedDetailUnavailable(false);
        }}
      >
        <span aria-hidden="true" className="mt-0.5 text-slate-500">{expanded ? "▾" : "▸"}</span>

        <span className="min-w-0 flex-1">
          <span className="block break-all font-semibold leading-snug text-slate-950">
            {safeText(item.name)}
          </span>

          <span className="mt-1 block text-xs leading-relaxed text-slate-500">
            {item.library} · {shownFiles} known download files · {item.placed_files} media placed
            {item.expected_archive_media !== null && !item.completed_at &&
              ` of ${item.expected_archive_media} expected`}
            {item.contains_archives && " · Archives"}
          </span>
        </span>

        <span className={`shrink-0 rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ${statusStyle[status] || "bg-slate-50 text-slate-700 ring-slate-200"}`}>
          {statusLabel}
        </span>
      </button>

      <div className="mt-2 space-y-2 pl-5">
        {displayItem?.processing?.current_file && (status === "processing" || status === "processing_stale") && (
          <p className="break-all text-xs text-indigo-800">{status === "processing_stale" ? "Last reported file" : "Processing"}: {safeText(displayItem?.processing?.current_file)}</p>
        )}
        {displayItem?.processing?.error && status === "processing_error" && (
          <p role="alert" className="text-xs text-red-800">{safeText(displayItem?.processing?.error)}</p>
        )}
        {displayItem?.processing?.current_file && status === "processing_error" && (
          <p className="break-all text-xs text-red-800">File: {safeText(displayItem?.processing?.current_file)}</p>
        )}
        {item.latest_placement_at && (
          <p className="text-xs text-slate-600">Last placed {placementTimeText(item.latest_placement_at)}</p>
        )}
        {progress && !item.completed_at && <DownloadProgress progress={progress} />}
        {(status === "extraction_active" || status === "awaiting_extraction") && (
          <p className="text-xs font-medium text-violet-800">
            {statusLabel} · Extraction progress unavailable
          </p>
        )}

        <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-500">
          <span>Submitted {dateText(item.created_at)}</span>
          {item.completed_at && <span>Completed {dateText(item.completed_at)}</span>}
          {item.completed_at && <span>{item.jd2_removed_at
            ? "JD2 records cleared"
            : "JD2 record cleanup pending"}</span>}
        </div>
      </div>

      {expanded && <SubmissionDetails item={item} onDetail={onDetail} />}
    </article>
  );
}

function Pagination<T>({
  page,
  onChange,
}: {
  page: Page<T>;
  onChange: (offset: number) => void;
}) {
  if (!page.offset && !page.has_more) return null;

  return (
    <div className="flex items-center justify-between gap-2 pt-2">
      <button
        type="button"
        className={button}
        disabled={page.offset === 0}
        onClick={() => onChange(Math.max(0, page.offset - page.limit))}
      >
        Previous
      </button>

      <span className="text-xs text-slate-500">
        {page.data.length
          ? `${page.offset + 1}–${page.offset + page.data.length}`
          : "No entries"}
      </span>

      <button
        type="button"
        className={button}
        disabled={!page.has_more}
        onClick={() => onChange(page.offset + page.limit)}
      >
        Next
      </button>
    </div>
  );
}

function Section({
  title,
  children,
  count,
  action,
}: {
  title: string;
  children: ReactNode;
  count?: number;
  action?: ReactNode;
}) {
  return (
    <section className="min-w-0 space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-bold text-slate-900">
          {title}
          {count !== undefined && (
            <span className="ml-2 rounded-full bg-slate-200 px-2 py-0.5 align-middle text-xs font-medium text-slate-600">
              {count} on page
            </span>
          )}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

function SubmissionForm({
  onSubmitted,
  available,
}: {
  onSubmitted: () => void;
  available: boolean;
}) {
  const [name, setName] = useState("");
  const [urls, setUrls] = useState("");
  const [archivePassword, setArchivePassword] = useState("");
  const [showArchivePassword, setShowArchivePassword] = useState(false);
  const [library, setLibrary] = useState<PlexLibrary>("Movies");
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState("");
  const [uncertain, setUncertain] = useState(false);
  const [expanded, setExpanded] = useState(true);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (submitting || uncertain || !available) return;

    setSubmitting(true);
    setMessage("");

    try {
      const result = await plexV2Api.submit({
        name: name.trim(),
        urls: urls.trim(),
        library,
        ...(archivePassword ? { archive_password: archivePassword } : {}),
      });

      if (result.outcome === "succeeded") {
        setName("");
        setUrls("");
        setArchivePassword("");
        setShowArchivePassword(false);
        setMessage("Submission accepted by JDownloader.");
      } else if (result.outcome === "unknown") {
        setUncertain(true);
        setMessage(
          "Submission outcome unknown. Check the monitor before retrying.",
        );
      } else {
        setMessage("Submission was not accepted. Check Attention Required.");
      }

      onSubmitted();
    } catch {
      setUncertain(true);
      setMessage(
        "Unable to confirm submission. Check the monitor and JD2 before retrying.",
      );
      onSubmitted();
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={submit} className={`${panel} min-w-0 space-y-3`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-bold">Submit download</h2>
          <p className="text-xs text-slate-500">Add a movie, season, or concert.</p>
        </div>
        <button type="button" className={button} aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>
          {expanded ? "Hide form" : "Show form"}
        </button>
      </div>

      {expanded && <>
      <div className="grid min-w-0 gap-3 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <label className="min-w-0 space-y-1 text-sm">
          <span className="font-medium">Name</span>
          <input
            required
            maxLength={250}
            value={name}
            onChange={event => setName(event.target.value)}
            className="input block min-w-0"
            placeholder="Movie, season or concert"
          />
        </label>

        <label className="min-w-0 space-y-1 text-sm">
          <span className="font-medium">Library</span>
          <select
            value={library}
            onChange={event => setLibrary(event.target.value as PlexLibrary)}
            className="input block min-w-0"
          >
            <option value="Movies">Movies</option>
            <option value="TV">TV</option>
            <option value="Concerts">Concerts</option>
          </select>
        </label>
      </div>

      <label className="block space-y-1 text-sm">
        <span className="font-medium">Download links</span>
        <textarea
          required
          maxLength={200000}
          rows={4}
          value={urls}
          onChange={event => setUrls(event.target.value)}
          className="input block min-w-0 resize-y"
          placeholder="One link per line"
        />
      </label>

      <div className="space-y-1 text-sm">
        <label htmlFor="plex-archive-password" className="block font-medium">
          Archive Password (optional)
        </label>
        <div className="flex min-w-0 gap-2">
          <input
            id="plex-archive-password"
            type={showArchivePassword ? "text" : "password"}
            autoComplete="off"
            value={archivePassword}
            onChange={event => setArchivePassword(event.target.value)}
            className="input block min-w-0 flex-1"
          />
          <button
            type="button"
            className={button}
            aria-label={showArchivePassword ? "Hide archive password" : "Show archive password"}
            aria-pressed={showArchivePassword}
            onClick={() => setShowArchivePassword(value => !value)}
          >
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" className="h-5 w-5">
              <path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z" />
              <circle cx="12" cy="12" r="3" />
              {!showArchivePassword && <path d="M3 3 21 21" />}
            </svg>
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-slate-500">
          All links entered here will belong to one submission.
        </p>
        <button
          type="submit"
          disabled={
            !available || submitting || uncertain ||
            !name.trim() || !urls.trim()
          }
          className="rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 disabled:opacity-50"
        >
          {submitting ? "Submitting…" : "Submit download"}
        </button>
      </div>
      </>}

      {message && (
        <p role="status" className="text-sm">{message}</p>
      )}

      {uncertain && (
        <button
          type="button"
          className={button}
          onClick={() => setUncertain(false)}
        >
          I've checked JD2 and the monitor
        </button>
      )}
    </form>
  );
}

function HistoryPanel() {
  const [kind, setKind] = useState<"placements" | "downloads">("placements");
  const [offset, setOffset] = useState(0);

  const [placements, setPlacements] =
    useState<Page<Placement> | null>(null);

  const [history, setHistory] =
    useState<Page<History> | null>(null);

  const [error, setError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();

    setPlacements(null);
    setHistory(null);
    setError(false);

    async function load() {
      try {
        if (kind === "placements") {
          const result = await plexV2Api.placements(
            offset, undefined, controller.signal,
          );
          if (!controller.signal.aborted) setPlacements(result);
        } else {
          const result = await plexV2Api.history(
            offset, controller.signal,
          );
          if (!controller.signal.aborted) setHistory(result);
        }
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    }

    void load();

    return () => controller.abort();
  }, [kind, offset]);

  return (
    <div className={`${panel} space-y-3`}>
      <div className="flex flex-wrap gap-2">
        <button
          className={button}
          type="button"
          aria-pressed={kind === "placements"}
          onClick={() => { setKind("placements"); setOffset(0); }}
        >
          Media placements
        </button>

        <button
          className={button}
          type="button"
          aria-pressed={kind === "downloads"}
          onClick={() => { setKind("downloads"); setOffset(0); }}
        >
          JD2 download history
        </button>
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-700">
          History could not be loaded.
        </p>
      )}

      {!placements && !history && !error && (
        <p className="text-sm text-slate-500">Loading history…</p>
      )}

      {placements?.data.map(item => (
        <PlacementRow key={item.id} item={item} />
      ))}

      {history?.data.map(item => (
        <div key={item.id} className="border-t border-slate-100 py-2">
          <div className="break-all text-sm font-medium">
            {safeText(item.name)}
          </div>

          <div className="text-xs text-slate-500">
            {item.historical_import
              ? "Historical JD2 import"
              : "Managed download"}
            {" · "}{dateText(item.archived_at)}
            {item.removal_confirmed_at && " · JD2 record cleared"}
          </div>
        </div>
      ))}

      {(placements?.data.length === 0 ||
        history?.data.length === 0) && (
        <p className="text-sm text-slate-500">No history entries.</p>
      )}

      {placements && <Pagination page={placements} onChange={setOffset} />}
      {history && <Pagination page={history} onChange={setOffset} />}
    </div>
  );
}

export default function PlexMonitorV2() {
  const [active, setActive] = useState<Page<Submission> | null>(null);
  const [attention, setAttention] = useState<Page<Submission> | null>(null);
  const [completed, setCompleted] = useState<Page<Submission> | null>(null);

  const [activeOffset, setActiveOffset] = useState(0);
  const [attentionOffset, setAttentionOffset] = useState(0);
  const [completedOffset, setCompletedOffset] = useState(0);

  const [historyWindow, setHistoryWindow] =
    useState<HistoryWindow>(storedHistoryWindow);

  function changeHistoryWindow(value: HistoryWindow) {
    setHistoryWindow(value);
    setCompletedOffset(0);
    setCompleted(null);

    try {
      window.localStorage.setItem(HISTORY_WINDOW_KEY, value);
    } catch {
      // The selection still works for this session.
    }
  }

  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [liveById, setLiveById] = useState<Record<string, LiveDownload | null>>({});
  const previousActiveIds = useRef<{ offset: number; ids: Set<string> } | null>(null);
  const [completedRefresh, setCompletedRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;

    async function load() {
      if (document.hidden) {
        timer = setTimeout(load, POLL_MS);
        return;
      }
      try {
        const [a, b] = await Promise.all([
          plexV2Api.submissions("active", activeOffset, controller.signal, "all", false),
          plexV2Api.submissions("attention", attentionOffset, controller.signal),
        ]);

        if (controller.signal.aborted) return;

        setActive(a);
        setAttention(b);
        const ids = new Set(a.data.map(item => item.id));
        if (previousActiveIds.current?.offset === activeOffset &&
            [...previousActiveIds.current.ids].some(id => !ids.has(id)))
          setCompletedRefresh(value => value + 1);
        previousActiveIds.current = { offset: activeOffset, ids };
        setError(false);
        setLastUpdated(new Date().toISOString());
      } catch {
        if (!controller.signal.aborted) setError(true);
      } finally {
        if (!controller.signal.aborted)
          timer = setTimeout(load, POLL_MS);
      }
    }

    void load();

    const onVisible = () => {
      if (!document.hidden) {
        clearTimeout(timer);
        void load();
      }
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [
    activeOffset,
    attentionOffset,
    refresh,
  ]);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      if (document.hidden) {
        timer = setTimeout(load, JD2_POLL_MS);
        return;
      }
      try {
        const page = await plexV2Api.submissions("active", activeOffset, controller.signal);
        if (!controller.signal.aborted) {
          setLiveById(Object.fromEntries(page.data.map(item => [item.id, item.live])));
        }
      } catch {
        // Lightweight placement polling remains available if JD2 is slow.
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(load, JD2_POLL_MS);
      }
    }
    void load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [activeOffset, refresh]);

  useEffect(() => {
    const controller = new AbortController();
    if (historyWindow !== "none") {
      void plexV2Api.submissions("completed", completedOffset, controller.signal, historyWindow)
        .then(page => { if (!controller.signal.aborted) setCompleted(page); })
        .catch(() => { if (!controller.signal.aborted) setError(true); });
    }
    return () => controller.abort();
  }, [completedOffset, historyWindow, refresh, completedRefresh]);

  const activeReady = active?.offset === activeOffset;
  const attentionReady = attention?.offset === attentionOffset;
  const completedReady = completed?.offset === completedOffset;

  const activeItems = activeReady && active
    ? active.data.map(item => ({ ...item, live: liveById[item.id] ?? null })) : [];

  const attentionItems =
    attentionReady && attention ? attention.data : [];

  const completedItems =
    completedReady && completed ? completed.data : [];

  const processing = activeItems.filter(
    item => ["awaiting_processing", "processing", "finalizing", "processing_stale"].includes(displayStatus(item)),
  );

  const unavailable = activeItems.filter(
    item => ["evidence_unavailable", "processing_error"].includes(displayStatus(item)),
  );

  const downloading = activeItems.filter(
    item => !processing.includes(item) && !unavailable.includes(item),
  );

  const needsAttention = [...attentionItems, ...unavailable];

  const refreshDashboard = () => setRefresh(value => value + 1);

  return (
    <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 text-slate-950 sm:px-6 lg:px-8 lg:py-8">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-black tracking-tight sm:text-3xl">Plex Monitor</h1>
          <p className="mt-1 text-sm text-slate-600">
            Submission-based download tracking
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={button} onClick={refreshDashboard}>
            Refresh
          </button>
        </div>
        <p className="w-full text-xs text-slate-500">
          {lastUpdated
            ? `Last refreshed: ${dateText(lastUpdated)}`
            : "Waiting for the first successful refresh"}
        </p>
      </header>

      {error && (
        <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm">
          The redesigned monitor is unavailable or not enabled.
          Previously loaded information may be stale.
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 min-[390px]:grid-cols-2 lg:grid-cols-4">
        {[
          { label: "Active downloads", count: activeReady ? downloading.length : null, icon: "↓", color: "bg-blue-50 text-blue-700" },
          { label: "Awaiting processor", count: activeReady ? processing.length : null, icon: "◷", color: "bg-indigo-50 text-indigo-700" },
          { label: "Attention required", count: attentionReady && activeReady ? needsAttention.length : null, icon: "!", color: "bg-amber-50 text-amber-800" },
          { label: "Completed", count: historyWindow === "none"
            ? "Hidden"
            : completedReady ? completedItems.length : null, icon: "✓", color: "bg-emerald-50 text-emerald-700" },
        ].map(({ label, count, icon, color }) => (
          <div key={label} className={`${panel} flex min-w-0 items-start justify-between gap-2 py-3`}>
            <div className="min-w-0">
              <div className="text-xs font-medium text-slate-600 sm:text-sm">{label}</div>
              <div className="mt-1 text-2xl font-bold leading-none">{count ?? "—"}</div>
              <div className="mt-1 text-xs text-slate-500">{label === "Completed" && historyWindow === "none" ? "Filtered out" : "Current page"}</div>
            </div>
            <span aria-hidden="true" className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-base font-bold ${color}`}>{icon}</span>
          </div>
        ))}
      </div>

      <SubmissionForm
        available={!!lastUpdated && !error}
        onSubmitted={refreshDashboard}
      />

      <Section title="Active downloads" count={activeReady ? downloading.length : undefined}>
        {activeReady && !error && downloading.length === 0 && (
          <EmptySection message="No active downloads on this page." />
        )}

        <div className="grid min-w-0 gap-3 lg:grid-cols-2">
          {downloading.map(item => (
            <SubmissionCard key={item.id} item={item} />
          ))}
        </div>
      </Section>

      <Section title="Processing queue" count={activeReady ? processing.length : undefined}>
        {activeReady && !error && processing.length === 0 && (
          <EmptySection message="No submissions awaiting the processor on this page." />
        )}

        <div className="grid min-w-0 gap-3 lg:grid-cols-2">
          {processing.map(item => (
            <SubmissionCard key={item.id} item={item} />
          ))}
        </div>
      </Section>

      <Section title="Attention required" count={attentionReady && activeReady ? needsAttention.length : undefined}>
        {attentionReady && activeReady && !error && needsAttention.length === 0 && (
          <EmptySection message="No attention items on this page." />
        )}

        <div className="grid min-w-0 gap-3 lg:grid-cols-2">
          {needsAttention.map(item => (
            <SubmissionCard key={item.id} item={item} />
          ))}
        </div>
      </Section>

      {active && active.offset === activeOffset &&
        (active.offset > 0 || active.has_more) && (
          <div className={panel}>
            <p className="text-sm font-medium">
              Active downloads and processing pages
            </p>
            <Pagination page={active} onChange={setActiveOffset} />
          </div>
        )}

      {attention && attention.offset === attentionOffset &&
        (attention.offset > 0 || attention.has_more) && (
          <div className={panel}>
            <p className="text-sm font-medium">
              Failed and unresolved submission pages
            </p>
            <Pagination page={attention} onChange={setAttentionOffset} />
          </div>
        )}

      <Section
        title="Completed submissions"
        count={
          completedReady && historyWindow !== "none"
            ? completedItems.length
            : undefined
        }
        action={<label className="flex flex-wrap items-center gap-2 text-sm">
          <span>Show completed:</span>
          <select
            value={historyWindow}
            onChange={event =>
              changeHistoryWindow(event.target.value as HistoryWindow)
            }
            className="rounded-lg border border-slate-300 bg-white px-3 py-2"
          >
            {historyWindows.map(option => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>}
      >
        {historyWindow === "none" ? (
          <EmptySection message="Completed submissions hidden. Permanent history remains available below." />
        ) : (
          <>
            {!completedReady && !error && (
              <EmptySection message="Loading completed submissions…" />
            )}

            {completedReady && !error && completedItems.length === 0 && (
              <EmptySection message="No completed submissions on this page within the selected window." />
            )}

            <div className="grid min-w-0 gap-3 lg:grid-cols-2">
              {completedItems.map(item => (
                <SubmissionCard key={item.id} item={item} />
              ))}
            </div>

            {completed && completed.offset === completedOffset && (
              <Pagination page={completed} onChange={setCompletedOffset} />
            )}
          </>
        )}
      </Section>

      <Section title="History">
        <button
          className={button}
          type="button"
          aria-expanded={showHistory}
          onClick={() => setShowHistory(value => !value)}
        >
          {showHistory ? "Hide history" : "Browse permanent history"}
        </button>

        {showHistory && <HistoryPanel />}
      </Section>
    </main>
  );
}
