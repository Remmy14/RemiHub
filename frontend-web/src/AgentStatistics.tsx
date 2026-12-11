import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { getAgentStatistics } from "./api/agentApi";
import type { StatisticsActivityDay, StatisticsCoverage, StatisticsData, StatisticsMetric, StatisticsPeriod } from "./api/agentApi";
import { statisticsRequestForRefresh } from "./agentStatisticsRequests";
import { activityCategory, calendarYear, displayMetric, displayToken, monthlyCompletions, newYorkDate } from "./agentStatisticsView";

const number = new Intl.NumberFormat();
const percent = (value: number) => `${Math.round(value * 100)}%`;
const duration = (seconds: number) => seconds < 60 ? `${Math.round(seconds)} sec` :
  seconds < 3600 ? `${Math.round(seconds / 60)} min` :
  seconds < 86400 ? `${(seconds / 3600).toFixed(1)} hr` : `${(seconds / 86400).toFixed(1)} days`;
const nice = (value: string) => value.replace(/_/g, " ").replace(/\b\w/g, (letter: string) => letter.toUpperCase());
const intervalLabel = { day: "Daily", week: "Weekly", month: "Monthly" } as const;
const localDate = (value: string) => {
  const date = new Date(`${value.slice(0, 10)}T12:00:00Z`);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }).format(date);
};
const observedDate = (value: string | null) => value ? new Intl.DateTimeFormat("en-US", {
  year: "numeric", month: "short", day: "numeric", timeZone: "America/New_York",
}).format(new Date(value)) : "Unavailable";

function CoverageNote({ status, samples, denominator }: { status: StatisticsCoverage; samples?: number; denominator?: number | null }) {
  if (status === "complete") return null;
  return <span className="text-xs font-semibold text-amber-800">
    {status === "unavailable" ? "No usable history" : "Partial history"}
    {samples != null && denominator != null ? ` · ${number.format(samples)} of ${number.format(denominator)} sampled` : ""}
  </span>;
}

function MetricCard({ title, value, note, coverage = "complete", emphasis = false }: {
  title: string; value: string; note?: string; coverage?: StatisticsCoverage; emphasis?: boolean;
}) {
  return <div className={`min-w-0 rounded-2xl border p-5 shadow-sm ${emphasis ? "border-blue-200 bg-gradient-to-br from-blue-950 to-blue-800 text-white" : "border-slate-200 bg-white text-slate-950"}`}>
    <p className={`text-sm font-semibold ${emphasis ? "text-blue-100" : "text-slate-600"}`}>{title}</p>
    <p className="mt-2 break-words text-3xl font-black tabular-nums sm:text-4xl">{value}</p>
    {note && <p className={`mt-2 text-xs ${emphasis ? "text-blue-100" : "text-slate-600"}`}>{note}</p>}
    {coverage !== "complete" && <div className={`mt-2 ${emphasis ? "rounded-md bg-white/90 px-2 py-1" : ""}`}><CoverageNote status={coverage} /></div>}
  </div>;
}

function Section({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-6">
    <div className="mb-5"><h3 className="text-xl font-black text-slate-950">{title}</h3>{subtitle && <p className="mt-1 text-sm text-slate-600">{subtitle}</p>}</div>
    {children}
  </section>;
}

function BarChart({ title, rows, color = "#2563eb" }: { title: string; rows: { label: string; value: number | null }[]; color?: string }) {
  const shown = rows.slice(-52);
  const maximum = Math.max(1, ...shown.map((row) => row.value ?? 0));
  const width = 600;
  const gap = 2;
  const step = width / Math.max(1, shown.length);
  return <div>
    <div className="mb-2 flex items-baseline justify-between gap-2"><h4 className="text-sm font-bold text-slate-800">{title}</h4><span className="text-xs text-slate-500">{rows.length > 52 ? "Latest 52 periods" : `${rows.length} periods`}</span></div>
    {shown.length ? <>
      <svg role="img" aria-label={title} viewBox="0 0 600 136" preserveAspectRatio="none" className="h-36 w-full overflow-visible rounded-lg bg-slate-50">
        <line x1="0" y1="124" x2="600" y2="124" stroke="#cbd5e1" />
        {shown.map((row, index) => {
          if (row.value == null) return null;
          const height = row.value === 0 ? 2 : Math.max(3, row.value / maximum * 110);
          return <rect key={`${row.label}-${index}`} x={index * step + 1} y={124 - height} width={Math.max(1, step - gap)} height={height} rx="2" fill={color}>
            <title>{row.label}: {number.format(row.value)}</title>
          </rect>;
        })}
      </svg>
      <div className="mt-1 flex justify-between text-xs text-slate-500"><span>{shown[0].label}</span><span>{shown[shown.length - 1].label}</span></div>
    </> : <p className="rounded-lg bg-slate-50 p-6 text-sm text-slate-600">No retained data for this period.</p>}
  </div>;
}

function ActivityHeatmap({ days, earliest }: { days: StatisticsActivityDay[]; earliest: string | null }) {
  const today = newYorkDate(new Date());
  const currentYear = Number(today.slice(0, 4));
  const earliestYear = earliest ? Math.min(Number(newYorkDate(earliest).slice(0, 4)), currentYear) : currentYear;
  const [requestedYear, setRequestedYear] = useState(currentYear);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const year = Math.max(earliestYear, Math.min(currentYear, requestedYear));
  const cells = useMemo(() => calendarYear(year, days, earliest, today), [year, days, earliest, today]);
  const max = Math.max(1, ...cells.map((cell) => cell.day?.completed_cards ?? 0));
  const leadingDays = (new Date(Date.UTC(year, 0, 1)).getUTCDay() + 6) % 7;
  const weekCount = Math.ceil((leadingDays + cells.length) / 7);
  const months = Array.from({ length: 12 }, (_, month) => ({
    label: new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" }).format(new Date(Date.UTC(year, month, 1))),
    column: Math.floor((leadingDays + Math.round((Date.UTC(year, month, 1) - Date.UTC(year, 0, 1)) / 86400000)) / 7) + 1,
  }));
  const selected = cells.find((cell) => cell.date === selectedDate);
  const describe = (date: string, day: StatisticsActivityDay | null, status: "observed" | "unavailable" | "future") =>
    status === "future" ? `${localDate(date)}: future date` : status === "unavailable" ? `${localDate(date)}: historical activity unavailable` :
      `${localDate(date)}: ${day?.completed_cards ?? 0} completed, ${day?.cards_created ?? 0} created${day?.total_tokens == null ? "; token total unavailable" : `, ${number.format(day?.total_tokens ?? 0)} reported tokens`}`;
  return <Section title="Activity calendar" subtitle="Each square is a New York calendar day. Blues show completed cards; teal and violet show other retained activity.">
    <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
      <span className="text-sm text-slate-600">{cells.filter((cell) => cell.status === "observed").length} retained days in {year}</span>
      <div role="group" className="flex items-center gap-2 text-sm font-semibold text-slate-700" aria-label="Calendar year navigation">
        <button type="button" onClick={() => { setRequestedYear(year - 1); setSelectedDate(null); }} disabled={year <= earliestYear} aria-label="Previous year" className="rounded-md border border-slate-300 px-2 py-1 disabled:opacity-40">‹</button>
        <span aria-live="polite">{year}</span>
        <button type="button" onClick={() => { setRequestedYear(year + 1); setSelectedDate(null); }} disabled={year >= currentYear} aria-label="Next year" className="rounded-md border border-slate-300 px-2 py-1 disabled:opacity-40">›</button>
      </div>
    </div>
    <div className="overflow-x-auto pb-2"><div className="flex w-max gap-2">
      <div aria-hidden="true" className="grid grid-rows-7 gap-1 pt-5 text-[10px] leading-3 text-slate-500">{["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((day) => <span key={day}>{day}</span>)}</div>
      <div>
        <div className="mb-2 grid gap-1 text-[10px] text-slate-500" style={{ gridTemplateColumns: `repeat(${weekCount}, 0.75rem)` }} aria-hidden="true">
          {months.map((month) => <span key={month.label} style={{ gridColumnStart: month.column }}>{month.label}</span>)}
        </div>
        <div className="grid w-max grid-flow-col grid-rows-7 gap-1" role="group" aria-label={`Activity calendar for ${year}`}>
          {Array.from({ length: leadingDays }, (_, index) => <span key={`offset-${index}`} aria-hidden="true" className="h-3 w-3" />)}
          {cells.map((cell) => {
            const day = cell.day;
            const category = day ? activityCategory(day) : "none";
            const color = cell.status === "future" ? "#ffffff" : cell.status === "unavailable" ? "#e2e8f0" : category === "completed" ? (day?.completed_cards ?? 0) / max > 0.66 ? "#1d4ed8" : (day?.completed_cards ?? 0) / max > 0.33 ? "#60a5fa" : "#bfdbfe" :
              category === "creation_and_tokens" ? "#0f766e" : category === "created" ? "#5eead4" : category === "tokens" ? "#a78bfa" : "#f1f5f9";
            const description = describe(cell.date, day, cell.status);
            return <button type="button" key={cell.date} title={description} aria-label={description} aria-pressed={selectedDate === cell.date} onClick={() => setSelectedDate(cell.date)} className="h-3 w-3 rounded-sm border border-slate-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-blue-700" style={{ backgroundColor: color }} />;
          })}
        </div>
      </div>
    </div></div>
    {selected && <p role="status" className="mt-2 text-sm text-slate-700">{describe(selected.date, selected.day, selected.status)}</p>}
    <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600" aria-label="Activity calendar legend">
      {([ ["#f1f5f9", "No reported activity"], ["#e2e8f0", "History unavailable"], ["#ffffff", "Future date"], ["#5eead4", "Cards created"], ["#a78bfa", "Reported token activity"], ["#0f766e", "Created and token activity"], ["#60a5fa", "Cards completed; darker means more"] ] as const).map(([color, label]) => <span key={label} className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="h-3 w-3 rounded-sm border border-slate-200" style={{ backgroundColor: color }} />{label}</span>)}
    </div>
    <p className="mt-3 text-xs text-slate-500">Showing retained all-time history. Dates before the earliest retained activity are unavailable, not zero. Days with unavailable token counters cannot be identified as token-active from this response.</p>
  </Section>;
}

function Breakdown({ title, rows, unit = "tokens" }: { title: string; rows: { label: string; value: number | null }[]; unit?: string }) {
  const max = Math.max(1, ...rows.map((row) => row.value ?? 0));
  return <div><h4 className="mb-3 text-sm font-bold text-slate-800">{title}</h4><div className="space-y-3">
    {rows.length ? rows.map((row, index) => <div key={`${row.label}-${index}`}>
      <div className="mb-1 flex justify-between gap-2 text-sm"><span className="truncate text-slate-700" title={row.label}>{row.label}</span><strong className="tabular-nums text-slate-950">{row.value == null ? "Unavailable" : number.format(row.value)}</strong></div>
      <div className="h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-blue-500" style={{ width: `${row.value == null ? 0 : row.value / max * 100}%` }} /></div>
    </div>) : <p className="text-sm text-slate-600">No {unit} data for this period.</p>}
  </div></div>;
}

function EfficiencyMetric({ label, metric, format = number.format }: { label: string; metric: StatisticsMetric | undefined; format?: (value: number) => string }) {
  return <div className="rounded-xl bg-slate-50 p-4"><p className="text-sm text-slate-600">{label}</p><p className="mt-1 text-2xl font-black tabular-nums text-slate-950">{displayMetric(metric, format)}</p>
    {metric && <div className="mt-2"><CoverageNote status={metric.coverage} samples={metric.sample_count} denominator={metric.denominator} /></div>}
  </div>;
}

function Record({ label, value, detail, coverage }: { label: string; value: string; detail?: string; coverage?: StatisticsCoverage }) {
  return <div className="rounded-xl border border-slate-200 bg-slate-50 p-4"><p className="text-sm font-semibold text-slate-600">{label}</p><p className="mt-1 text-xl font-black tabular-nums text-slate-950">{value}</p>{detail && <p className="mt-1 text-xs text-slate-600">{detail}</p>}{coverage && <CoverageNote status={coverage} />}</div>;
}

function PerformanceDashboard({ data }: { data: StatisticsData }) {
  const tokens = data.summary.period_token_consumption;
  const isShort = data.period === "7d" || data.period === "30d";
  const [completionInterval, setCompletionInterval] = useState<"auto" | "day" | "week" | "month">("auto");
  const [tokenInterval, setTokenInterval] = useState<"auto" | "day" | "week">("auto");
  const completionUnit = completionInterval === "auto" ? data.period === "all" ? "month" : isShort ? "day" : "week" : completionInterval;
  const tokenUnit = tokenInterval === "auto" ? isShort ? "day" : "week" : tokenInterval;
  const completionTrend = completionUnit === "month" ? monthlyCompletions(data.trends.daily_completions) :
    completionUnit === "day" ? data.trends.daily_completions.map((row) => ({ label: row.day, value: row.completed })) :
      data.trends.weekly_completions.map((row) => ({ label: row.week_start, value: row.completed }));
  const tokenTrend = (tokenUnit === "day" ? data.trends.daily_tokens : data.trends.weekly_tokens).map((row) => ({ label: row.day ?? row.week_start ?? "", value: row.total_tokens }));
  const completionCoverage = data.coverage.metrics.cards_completed ?? "unavailable";
  return <div className="space-y-5">
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <MetricCard emphasis title="Cards completed" value={completionCoverage === "unavailable" ? "Unavailable" : number.format(data.summary.cards_completed)} note={completionCoverage === "unavailable" ? "No retained completion history" : `${number.format(data.summary.cards_created)} created · ${data.summary.average_cards_completed_per_week.toFixed(1)} completed per week`} coverage={completionCoverage} />
      <MetricCard title="Reported tokens" value={displayToken(tokens.total_tokens, tokens.coverage)} note={`${number.format(tokens.available_execution_count)} turns with usage`} coverage={tokens.coverage} />
      <MetricCard title="Average completion" value={displayMetric(data.efficiency.creation_to_completion_seconds, duration)} note="From card creation to completion" coverage={data.efficiency.creation_to_completion_seconds.coverage} />
      <MetricCard title="First-pass approval" value={displayMetric(data.efficiency.first_pass_review_approval_rate, percent)} note={`${number.format(data.efficiency.first_pass_review_approved)} approved first decisions`} coverage={data.efficiency.first_pass_review_approval_rate.coverage} />
    </div>

    <div className="grid gap-5 lg:grid-cols-2">
      <Section title="Work over time" subtitle="Completed cards, counted once per card.">
        <label className="mb-3 block text-xs font-semibold text-slate-700">Group by <select value={completionInterval} onChange={(event) => setCompletionInterval(event.target.value as typeof completionInterval)} className="ml-2 rounded-md border border-slate-300 bg-white px-2 py-1"><option value="auto">Suggested</option><option value="day">Day</option><option value="week">Week</option><option value="month">Month</option></select></label>
        <BarChart title={`${intervalLabel[completionUnit]} completions`} rows={completionTrend} />
      </Section>
      <Section title="Token use over time" subtitle="Reported Codex turns, including retry consumption. Missing days have no bar.">
        <label className="mb-3 block text-xs font-semibold text-slate-700">Group by <select value={tokenInterval} onChange={(event) => setTokenInterval(event.target.value as typeof tokenInterval)} className="ml-2 rounded-md border border-slate-300 bg-white px-2 py-1"><option value="auto">Suggested</option><option value="day">Day</option><option value="week">Week</option></select></label>
        <BarChart title={`${intervalLabel[tokenUnit]} tokens`} rows={tokenTrend} color="#0891b2" /><div className="mt-3"><CoverageNote status={tokens.coverage} samples={tokens.total_token_sample_count} denominator={tokens.execution_count} /></div>
      </Section>
    </div>
    <Section title="Where the work went" subtitle="Card platform and reported Codex usage across this period.">
      <div className="mb-5 rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
        <span className="font-semibold">Phase and model token totals:</span> {number.format(tokens.available_execution_count)} turns with available usage; {number.format(tokens.unavailable_execution_count)} unavailable turns; {number.format(tokens.missing_usage_run_count)} runs without usage records.
        <span className="ml-2"><CoverageNote status={tokens.coverage} /></span>
      </div>
      <div className="grid gap-8 md:grid-cols-2 xl:grid-cols-3">
        <Breakdown title="Completed cards by platform" unit="card" rows={data.breakdowns.cards_completed_by_scope.map((row) => ({ label: nice(row.repository_scope), value: row.count }))} />
        <Breakdown title="Tokens by phase" rows={data.breakdowns.tokens_by_lifecycle_phase.map((row) => ({ label: nice(row.stage ?? row.phase ?? "Unknown"), value: row.total_tokens }))} />
        <Breakdown title="Tokens by actual model" rows={data.breakdowns.tokens_by_actual_model.map((row) => ({ label: row.actual_model ?? "Unknown", value: row.total_tokens }))} />
      </div>
      <p className="mt-5 text-xs text-slate-600">Card type is not retained as a separate field. Unknown model means the actual model was not verified.</p>
    </Section>

    <Section title="How the Agent works" subtitle="Rates and averages include only the samples described by the retained data.">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <EfficiencyMetric label="Tokens per completed card" metric={data.summary.completion_cohort_average_total_tokens} />
        <EfficiencyMetric label="Cache hit rate" metric={tokens.cache_hit_rate} format={percent} />
        <EfficiencyMetric label="Execution failure rate" metric={data.efficiency.execution_failure_rate} format={percent} />
        <EfficiencyMetric label="Execution retry rate" metric={data.efficiency.execution_retry_rate} format={percent} />
      </div>
      <div className="mt-5 grid gap-6 md:grid-cols-2">
        <div><h4 className="mb-3 text-sm font-bold text-slate-800">Token mix</h4><div className="grid grid-cols-2 gap-3">
          {([ ["Fresh input", tokens.fresh_input_tokens, "fresh_input_tokens"], ["Cached input", tokens.cached_input_tokens, "cached_input_tokens"], ["Output", tokens.output_tokens, "output_tokens"] ] as const).map(([label, value, key]) => <div key={key} className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-600">{label}</p><p className="text-lg font-bold tabular-nums">{displayToken(value, tokens.metric_coverage[key]?.status ?? "unavailable")}</p><CoverageNote status={tokens.metric_coverage[key]?.status ?? "unavailable"} /></div>)}
        </div></div>
        <div><h4 className="mb-3 text-sm font-bold text-slate-800">Iterations and retries</h4><div className="grid grid-cols-2 gap-3">
          {[["Implementation runs", data.efficiency.implementation_iterations], ["Review runs", data.efficiency.review_iterations], ["Correction cycles", data.efficiency.review_correction_cycles], ["Worker retries", data.efficiency.worker_execution_retries]].map(([label, value]) => <div key={label} className="rounded-lg bg-slate-50 p-3"><p className="text-xs text-slate-600">{label}</p><p className="text-lg font-bold tabular-nums">{number.format(value as number)}</p></div>)}
        </div></div>
      </div>
      <div className="mt-5 grid gap-3 sm:grid-cols-3">
        {(["planning", "implementation", "deployment"] as const).map((phase) => <EfficiencyMetric key={phase} label={`${nice(phase)} run duration`} metric={data.efficiency.phase_durations_seconds[phase]} format={duration} />)}
      </div>
      <p className="mt-3 text-xs text-slate-600">Review duration is not provided by the Statistics API. Worker retries are separate from new implementation or review runs.</p>
    </Section>

  </div>;
}

function LifetimeDashboard({ data }: { data: StatisticsData }) {
  const records = data.records;
  const tokens = data.summary.period_token_consumption;
  const createdCoverage = data.coverage.metrics.cards_created ?? "unavailable";
  const completedCoverage = data.coverage.metrics.cards_completed ?? "unavailable";
  return <div className="space-y-5">
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <MetricCard title="Total cards created" value={createdCoverage === "unavailable" ? "Unavailable" : number.format(data.summary.cards_created)} coverage={createdCoverage} />
      <MetricCard title="Total cards completed" value={completedCoverage === "unavailable" ? "Unavailable" : number.format(data.summary.cards_completed)} coverage={completedCoverage} />
      <MetricCard title="Total reported tokens" value={displayToken(tokens.total_tokens, tokens.coverage)} note={`${number.format(tokens.available_execution_count)} turns with usage`} coverage={tokens.coverage} />
      <MetricCard title="Average creation to completion" value={displayMetric(data.efficiency.creation_to_completion_seconds, duration)} note="From card creation to completion" coverage={data.efficiency.creation_to_completion_seconds.coverage} />
    </div>
    <ActivityHeatmap days={data.activity} earliest={data.coverage.earliest_observed_activity_at} />
    <Section title="All-time records" subtitle="These records cover all retained history and do not change with the reporting period.">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Record label="Most cards in a day" value={records.most_cards_completed_day ? number.format(records.most_cards_completed_day.value) : "Unavailable"} detail={records.most_cards_completed_day ? localDate(records.most_cards_completed_day.date) : undefined} />
        <Record label="Most cards in a week" value={records.most_cards_completed_week ? number.format(records.most_cards_completed_week.value) : "Unavailable"} detail={records.most_cards_completed_week ? `Week of ${localDate(records.most_cards_completed_week.week_start)}` : undefined} />
        <Record label="Most tokens in a day" value={records.most_tokens_day ? number.format(records.most_tokens_day.value) : "Unavailable"} detail={records.most_tokens_day ? localDate(records.most_tokens_day.date) : undefined} coverage={records.most_tokens_day?.coverage} />
        <Record label="Most tokens in a week" value={records.most_tokens_week ? number.format(records.most_tokens_week.value) : "Unavailable"} detail={records.most_tokens_week ? `Week of ${localDate(records.most_tokens_week.week_start)}` : undefined} coverage={records.most_tokens_week?.coverage} />
        <Record label="Highest-token card" value={records.highest_tokens_single_card ? number.format(records.highest_tokens_single_card.total_tokens) : "Unavailable"} detail={records.highest_tokens_single_card?.title} coverage={records.highest_tokens_single_card?.coverage} />
        <Record label="Longest active-day streak" value={data.coverage.earliest_observed_activity_at ? `${number.format(records.longest_activity_streak_days)} days` : "Unavailable"} detail={data.coverage.earliest_observed_activity_at ? `Current streak: ${number.format(records.current_activity_streak_days)} days · Active days require a completed card` : undefined} />
        <Record label="Fastest completed card" value={records.fastest_completed_card ? duration(records.fastest_completed_card.duration_seconds) : "Unavailable"} detail={records.fastest_completed_card?.title} />
        <Record label="Longest completed card" value={records.longest_completed_card ? duration(records.longest_completed_card.duration_seconds) : "Unavailable"} detail={records.longest_completed_card?.title} />
      </div>
    </Section>

    <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
      <h3 className="font-bold">About this history</h3>
      <p className="mt-1">All time means retained records. Earliest activity: {observedDate(data.coverage.earliest_observed_activity_at)}. Earliest completion: {observedDate(data.coverage.earliest_completion_at)}. Earliest available tokens: {observedDate(data.coverage.earliest_token_usage_at)}.</p>
      {data.coverage.notes.map((note, index) => <p className="mt-1" key={index}>{note}</p>)}
    </div>
  </div>;
}

export default function AgentStatistics() {
  const [period, setPeriod] = useState<StatisticsPeriod>("30d");
  const [performance, setPerformance] = useState<StatisticsData | null>(null);
  const [lifetime, setLifetime] = useState<StatisticsData | null>(null);
  const [performanceLoading, setPerformanceLoading] = useState(true);
  const [lifetimeLoading, setLifetimeLoading] = useState(true);
  const [performanceError, setPerformanceError] = useState<string | null>(null);
  const [lifetimeError, setLifetimeError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const request = useMemo(() => statisticsRequestForRefresh(getAgentStatistics), [reload]);
  useEffect(() => {
    let active = true;
    setPerformanceLoading(true);
    setPerformance(null);
    setPerformanceError(null);
    request(period).then((result) => { if (active) setPerformance(result); })
      .catch((caught: unknown) => { if (active) setPerformanceError(caught instanceof Error ? caught.message : "Performance statistics could not be loaded."); })
      .finally(() => { if (active) setPerformanceLoading(false); });
    return () => { active = false; };
  }, [period, request]);
  useEffect(() => {
    let active = true;
    setLifetimeLoading(true);
    setLifetime(null);
    setLifetimeError(null);
    request("all").then((result) => { if (active) setLifetime(result); })
      .catch((caught: unknown) => { if (active) setLifetimeError(caught instanceof Error ? caught.message : "Lifetime statistics could not be loaded."); })
      .finally(() => { if (active) setLifetimeLoading(false); });
    return () => { active = false; };
  }, [request]);
  return <section aria-label="Agent Statistics" className="mb-6 space-y-5">
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div><p className="text-xs font-bold uppercase tracking-widest text-blue-700">Agent insights</p><h2 className="mt-1 text-3xl font-black text-slate-950">Statistics</h2><p className="mt-1 text-sm text-slate-600">A clear view of completed work, Codex usage, and Agent progress.</p></div>
      <div className="flex flex-wrap items-center gap-2"><label htmlFor="statistics-period" className="text-sm font-semibold text-slate-700">Performance period</label><select id="statistics-period" value={period} onChange={(event) => setPeriod(event.target.value as StatisticsPeriod)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
        <option value="7d">Last 7 days</option><option value="30d">Last 30 days</option><option value="90d">Last 90 days</option><option value="all">All retained time</option>
      </select><button type="button" onClick={() => setReload((value) => value + 1)} disabled={performanceLoading || lifetimeLoading} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">Refresh</button></div>
    </header>
    <section aria-label="Performance overview" className="space-y-5">
      <div><h3 className="text-2xl font-black text-slate-950">Performance overview</h3><p className="mt-1 text-sm text-slate-600">Results for the selected performance period.</p></div>
      {performanceLoading && <p role="status" className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600">Loading performance statistics…</p>}
      {performanceError && <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">Performance statistics could not be loaded: {performanceError}</div>}
      {performance && performance.period === period && <PerformanceDashboard data={performance} />}
    </section>
    <section aria-label="Lifetime statistics" className="space-y-5 border-t-2 border-slate-200 pt-6">
      <div><h3 className="text-2xl font-black text-slate-950">Lifetime statistics</h3><p className="mt-1 text-sm text-slate-600">All retained Agent history, independent of the performance period.</p></div>
      {lifetimeLoading && <p role="status" className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-600">Loading lifetime statistics…</p>}
      {lifetimeError && <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">Lifetime statistics could not be loaded: {lifetimeError}</div>}
      {lifetime && <><p className="text-xs text-slate-600">Calendar: {lifetime.timezone}; weeks begin {lifetime.week_starts_on}. Historical figures reflect retained records.</p><LifetimeDashboard data={lifetime} /></>}
    </section>
  </section>;
}
