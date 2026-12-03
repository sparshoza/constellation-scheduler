import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

// The type scale's own names (tokens.css), so text-body merges as a font size and never knocks
// out a text colour such as text-on-primary.
const twMerge = extendTailwindMerge({
  extend: { theme: { text: ["title", "section", "figure", "body", "small"] } },
});

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
