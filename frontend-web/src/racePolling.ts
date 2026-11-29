export function createNonOverlappingPoll(task: (isActive: () => boolean) => Promise<void>) {
  let active = true;
  let inFlight = false;

  return {
    run: async () => {
      if (!active || inFlight) return;
      inFlight = true;
      try {
        await task(() => active);
      } finally {
        inFlight = false;
      }
    },
    stop: () => { active = false; },
  };
}
