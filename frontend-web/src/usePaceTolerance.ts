import { useEffect, useState } from "react";
import { loadPacePreference } from "./api/pacePreferencesApi";
import { useAuth } from "./auth/AuthProvider";
import { DEFAULT_PACE_TOLERANCE } from "./usageMetrics";

export function usePaceTolerance() {
  const { user } = useAuth();
  const [value, setValue] = useState(DEFAULT_PACE_TOLERANCE);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState(false);
  useEffect(() => {
    let active = true;
    setReady(false);
    setError(false);
    void loadPacePreference(user?.id).then((preference) => {
      if (active) {
        const points = preference.pace_tolerance_points;
        if (Number.isInteger(points) && points >= 0 && points <= 100) {
          setValue(points);
          setReady(true);
        } else setError(true);
      }
    }).catch(() => { if (active) setError(true); });
    return () => { active = false; };
  }, [user?.id]);
  return { tolerance: value, ready, error };
}
