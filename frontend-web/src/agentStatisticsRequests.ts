import type { StatisticsData, StatisticsPeriod } from "./api/agentApi";

// One loader is created per refresh. Lifetime and all-time performance share its response.
export function statisticsRequestForRefresh(fetchStatistics: (period: StatisticsPeriod) => Promise<StatisticsData>) {
  let allTime: Promise<StatisticsData> | null = null;
  return (period: StatisticsPeriod): Promise<StatisticsData> => {
    if (period !== "all") return fetchStatistics(period);
    if (!allTime) allTime = fetchStatistics("all");
    return allTime;
  };
}
