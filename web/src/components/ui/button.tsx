import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

// Flat, tight-radius buttons: one near-black primary per screen, grey secondaries, quiet ghosts.
// Colour changes on hover are instant; only the press moves (transform), and not at all under
// reduced motion.
const buttonVariants = cva(
  [
    "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap",
    "rounded-control font-medium select-none",
    "transition-transform duration-(--duration-press) ease-(--ease-out)",
    "active:scale-[0.97] motion-reduce:active:scale-100",
    "disabled:opacity-60",
  ],
  {
    variants: {
      variant: {
        primary: "bg-primary text-on-primary hover:bg-primary-hover",
        secondary: "bg-raised text-text hover:bg-raised-hover",
        ghost: "text-text hover:bg-raised",
      },
      size: {
        default: "h-11 px-4 text-sm sm:h-9",
        sm: "h-11 px-3 text-xs sm:h-8",
      },
    },
    defaultVariants: { variant: "secondary", size: "default" },
  },
);

type ButtonProps = ComponentProps<"button"> & VariantProps<typeof buttonVariants>;

function Button({ className, variant, size, type = "button", ...props }: ButtonProps) {
  return (
    <button
      type={type}
      data-variant={variant ?? "secondary"}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  );
}

export { Button };
