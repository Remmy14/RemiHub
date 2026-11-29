import React, { useEffect, useState } from 'react';
import { averageComparison, positionMovement } from './racePresentation';
import { createNonOverlappingPoll } from './racePolling';

type DriverEntry = {
  name: string;
  number: string;
  position: number;
  starting_position?: number | null;
};

type StandingEntry = {
  name: string;
  average_position: number;
  original_average_position?: number | null;
  drivers: DriverEntry[];
};

type PoolSummary = {
  id: number;
  name: string;
  participantCount: number;
};

type LeaderboardState = {
  poolId: number;
  standings: StandingEntry[];
  updatedAt: string;
  raceStatus: string | null;
  error: string | null;
};

export function RaceStandings({ standings, raceStatus }: {
  standings: StandingEntry[];
  raceStatus: string | null;
}) {
  return (
    <>
      {raceStatus === 'RACE_COMPLETED' && standings.some((entry) =>
        averageComparison(raceStatus, entry.original_average_position, entry.average_position) !== null
      ) && (
        <p className="text-sm text-gray-500 mb-4">Average position · Lower is better</p>
      )}
      {standings.map((entry, index) => {
        const comparison = averageComparison(
          raceStatus, entry.original_average_position, entry.average_position,
        );
        return (
          <div
            key={entry.name}
            className={`rounded-xl shadow-md p-4 mb-4 border ${
              entry.drivers.some((driver) => driver.position === 1)
                ? 'bg-yellow-100 border-yellow-300'
                : 'bg-white border-gray-200'
            }`}
          >
            <div className="flex flex-wrap justify-between items-start gap-x-4 gap-y-2 mb-2">
              <h2 className="text-lg font-semibold min-w-0 break-words">
                {index + 1} - {entry.name}
              </h2>
              {comparison ? (
                <div className="w-full sm:w-auto max-w-full min-w-0 sm:ml-auto text-left sm:text-right">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1 sm:justify-end">
                    <div>
                      <span className="block text-[10px] font-semibold tracking-wide text-gray-500">DRAFT AVG</span>
                      <span className="text-sm text-gray-500">{comparison.draft}</span>
                    </div>
                    <span className="text-gray-400" aria-hidden="true">→</span>
                    <div>
                      <span className="block text-[10px] font-semibold tracking-wide text-gray-500">FINAL AVG</span>
                      <span className="text-lg font-bold text-blue-900">{comparison.final}</span>
                    </div>
                  </div>
                  <div className={`text-xs font-medium ${
                    comparison.direction === 'better' ? 'text-green-700' :
                    comparison.direction === 'worse' ? 'text-red-700' : 'text-gray-500'
                  }`}>
                    {comparison.direction === 'equal' ? 'No change' :
                      `${comparison.direction === 'better' ? '↑' : '↓'} ${comparison.change} ${comparison.direction}`}
                  </div>
                </div>
              ) : (
                <div className="text-right text-sm bg-blue-100 text-blue-800 px-2 py-1 rounded-full">
                  <span>Avg Pos: {typeof entry.average_position === 'number'
                    ? entry.average_position.toFixed(2) : '—'}</span>
                </div>
              )}
            </div>
            <ul className="pl-4 list-disc text-sm text-gray-700">
              {entry.drivers.map((driver) => (
                <li key={driver.number}>
                  <span className="font-bold">{driver.position}</span> - #
                  {driver.number} {driver.name}
                  {positionMovement(driver.starting_position, driver.position)}
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </>
  );
}

const RaceScreen: React.FC = () => {
  const [leaderboard, setLeaderboard] = useState<LeaderboardState | null>(null);
  const [pools, setPools] = useState<PoolSummary[]>([]);
  const [selectedPool, setSelectedPool] = useState<PoolSummary | null>(null);
  const currentLeaderboard = leaderboard?.poolId === selectedPool?.id ? leaderboard : null;

  // Load pool list once
  useEffect(() => {
    const loadPools = async () => {
      try {
        const res = await fetch('/race/getPools');
        const data = await res.json();
        if (Array.isArray(data)) {
          setPools(data);
          setSelectedPool(data[0]); // Default to first
        }
      } catch (err) {
        console.error('Failed to load pools', err);
      }
    };

    loadPools();
  }, []);

  // Load leaderboard anytime pool changes
  useEffect(() => {
    if (!selectedPool) return;

    const poolId = selectedPool.id;
    const poller = createNonOverlappingPoll(async (isActive) => {
      try {
        const res = await fetch(`/race/getLeaderboard?pool_id=${poolId}`);
        const data = await res.json();
        if (!isActive()) return;
        setLeaderboard({
          poolId,
          standings: data.success && Array.isArray(data.standings) ? data.standings : [],
          updatedAt: data.updatedAt ?? '',
          raceStatus: data.race_status ?? null,
          error: data.success && Array.isArray(data.standings)
            ? null : data.message || 'Leaderboard is not available.',
        });
      } catch (err) {
        if (!isActive()) return;
        console.error('Fetch error:', err);
        setLeaderboard({
          poolId, standings: [], updatedAt: '', raceStatus: null,
          error: 'Failed to fetch leaderboard.',
        });
      }
    });

    poller.run();
    const interval = setInterval(poller.run, 3000);
    return () => { poller.stop(); clearInterval(interval); };
  }, [selectedPool]);

  return (
      <div className="p-4 max-w-3xl mx-auto font-sans text-gray-800">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-2xl font-bold">Indy 500 Pool Standings</h1>
          <a
            href="/race/draft"
            className="rounded-md border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-600 hover:bg-gray-100 hover:text-gray-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
          >
            View Draft
          </a>
        </div>

        <div className="flex justify-between items-center mb-4 flex-wrap gap-2">
          <div className="flex items-center">
            <label className="font-semibold text-gray-700 mr-2">Pool:</label>
            <div className="relative inline-block">
              <select
                  value={selectedPool?.id ?? ''}
                  onChange={(e) => {
                    const poolId = parseInt(e.target.value);
                    const selected = pools.find((p) => p.id === poolId) || null;
                    setSelectedPool(selected);
                  }}
                  className="appearance-none rounded-md border border-gray-300 bg-white py-2 pl-3 pr-8 text-sm text-gray-700 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"
              >
                {pools.map((pool) => (
                    <option key={pool.id} value={pool.id}>
                      {pool.name}
                    </option>
                ))}
              </select>
              <div className="pointer-events-none absolute inset-y-0 right-0 flex items-center pr-2 text-gray-400">
                <svg
                    className="h-4 w-4"
                    viewBox="0 0 20 20"
                    fill="currentColor"
                    aria-hidden="true"
                >
                  <path
                      fillRule="evenodd"
                      d="M5.23 7.21a.75.75 0 011.06.02L10 10.94l3.71-3.71a.75.75 0 111.06 1.06l-4.24 4.25a.75.75 0 01-1.06 0L5.25 8.27a.75.75 0 01-.02-1.06z"
                      clipRule="evenodd"
                  />
                </svg>
              </div>
            </div>
          </div>

          <div className="text-sm text-gray-500">
            Last updated: {currentLeaderboard?.updatedAt
              ? new Date(currentLeaderboard.updatedAt).toLocaleTimeString() : 'Loading...'}
          </div>
        </div>

        {currentLeaderboard?.error && (
            <div className="text-red-500 italic text-center mb-4">{currentLeaderboard.error}</div>
        )}

        {currentLeaderboard && currentLeaderboard.standings.length > 0 && (
          <RaceStandings standings={currentLeaderboard.standings} raceStatus={currentLeaderboard.raceStatus} />
        )}
      </div>
  );
};

export default RaceScreen;
