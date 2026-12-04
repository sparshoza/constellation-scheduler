import { useEffect, useState } from "react";
import { HOUR_MS } from "./view";

/** The planning horizon in hours, shared by the timeline and the dry-run window check. */
export const HORIZON_H = 72;

/** The current UTC hour, rechecked every minute so the horizon follows the clock in a tab left open. */
export function useCurrentHour(): number {
  const hour = () => Math.floor(Date.now() / HOUR_MS) * HOUR_MS;
  const [current, setCurrent] = useState(hour);
  useEffect(() => {
    const timer = window.setInterval(() => setCurrent(hour()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  return current;
}
