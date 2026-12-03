import { useEffect } from "react";
import { Button } from "@/components/ui/button";

const SHOW_MS = 10_000;

/** Says once that the stored sandbox was gone (expired, unknown, or its preset ended) and a fresh one loaded. Closes itself after 10 s. */
export function RenewalToast({ onDismiss }: { onDismiss: () => void }) {
  useEffect(() => {
    const timer = window.setTimeout(onDismiss, SHOW_MS);
    return () => window.clearTimeout(timer);
  }, [onDismiss]);

  return (
    <div
      role="status"
      aria-live="polite"
      className="toast-enter fixed right-4 bottom-4 z-10 flex max-w-toast items-center gap-3 rounded-card border border-border bg-surface py-2 pr-2 pl-4 text-text"
    >
      <p>Your previous sandbox is no longer available, so a fresh one was loaded.</p>
      <Button size="sm" variant="ghost" onClick={onDismiss}>
        Dismiss
      </Button>
    </div>
  );
}
