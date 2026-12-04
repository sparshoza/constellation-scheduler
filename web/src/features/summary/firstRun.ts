// The phone summary runs one schedule when the sandbox has no plan yet. Once per page load: a
// remount (the window crossing the breakpoint and back) never runs it again, and nothing retries.

let claimed = false;

/** True the first time it is called in a page load, false after. */
export function claimFirstRun(): boolean {
  if (claimed) return false;
  claimed = true;
  return true;
}

export function resetFirstRunForTests(): void {
  claimed = false;
}
