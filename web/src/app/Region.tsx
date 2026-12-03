import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** A titled panel of the one-screen layout. */
export function Region({
  id,
  title,
  note,
  aside,
  className,
  children,
}: {
  id: string;
  title: string;
  note?: string;
  aside?: ReactNode;
  className?: string;
  children?: ReactNode;
}) {
  return (
    <section
      aria-labelledby={`${id}-title`}
      className={cn("flex min-w-0 flex-col gap-3 rounded-card border border-border bg-surface p-4", className)}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id={`${id}-title`} className="text-[length:var(--fs-section)] font-medium">
          {title}
        </h2>
        {aside}
      </div>
      {note && <p className="text-muted">{note}</p>}
      {children}
    </section>
  );
}
