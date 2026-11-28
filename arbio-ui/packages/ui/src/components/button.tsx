"use client"

import { Button as ButtonPrimitive } from "@base-ui/react/button"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "cn"

const buttonVariants = cva(
  "group/button inline-flex shrink-0 items-center justify-center rounded-lg border border-transparent bg-clip-padding text-sm font-medium whitespace-nowrap transition-[color,background-color,border-color,box-shadow,scale] duration-150 ease-out outline-none select-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/25 motion-safe:active:not-aria-[haspopup]:scale-[0.97] disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-2 aria-invalid:ring-destructive/20 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-primary/80",
        brand:
          "bg-brand text-brand-foreground hover:bg-brand-hover",
        outline:
          "border-border bg-background hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground dark:border-input dark:bg-input/30 dark:hover:bg-input/50",
        secondary:
          "bg-secondary text-secondary-foreground hover:bg-[color-mix(in_oklch,var(--secondary),var(--foreground)_5%)] aria-expanded:bg-secondary aria-expanded:text-secondary-foreground",
        ghost:
          "hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground dark:hover:bg-muted/50",
        destructive:
          "bg-destructive/10 text-destructive hover:bg-destructive/20 focus-visible:border-destructive/40 focus-visible:ring-destructive/20 dark:bg-destructive/20 dark:hover:bg-destructive/30 dark:focus-visible:ring-destructive/40",
        link: "text-primary underline-offset-4 hover:underline",
        // Tactile ink button: gradient stroke, drop shadow and inner glow (see .tactile-surface in globals.css).
        tactile:
          "tactile-surface icon-sheen-inverse text-primary-foreground shadow-tactile [--tf:var(--tactile-fill)] [--ts:var(--tactile-stroke)] hover:[--tf:var(--tactile-fill-hover)] active:shadow-tactile-pressed",
        // Tactile neutral button, for suggestion chips and secondary actions.
        "tactile-soft":
          "tactile-surface icon-sheen text-foreground shadow-tactile-soft [--tf:var(--tactile-soft-fill)] [--ts:var(--tactile-soft-stroke)] hover:[--tf:var(--tactile-soft-fill-hover)] active:shadow-tactile-soft-pressed aria-expanded:[--tf:var(--tactile-soft-fill-hover)]",
      },
      size: {
        default:
          "h-8 gap-1.5 px-2.5 has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2",
        xs: "h-6 gap-1 rounded-[min(var(--radius-md),10px)] px-2 text-xs in-data-[slot=button-group]:rounded-lg has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5 [&_svg:not([class*='size-'])]:size-3",
        sm: "h-7 gap-1 rounded-[min(var(--radius-md),12px)] px-2.5 text-[0.8rem] in-data-[slot=button-group]:rounded-lg has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5 [&_svg:not([class*='size-'])]:size-3.5",
        lg: "h-9 gap-1.5 px-2.5 has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2",
        icon: "size-8",
        "icon-xs":
          "size-6 rounded-[min(var(--radius-md),10px)] in-data-[slot=button-group]:rounded-lg [&_svg:not([class*='size-'])]:size-3",
        "icon-sm":
          "size-7 rounded-[min(var(--radius-md),12px)] in-data-[slot=button-group]:rounded-lg",
        "icon-lg": "size-9",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

function Button({
  className,
  variant = "default",
  size = "default",
  ...props
}: ButtonPrimitive.Props & VariantProps<typeof buttonVariants>) {
  return (
    <ButtonPrimitive
      data-slot="button"
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
}

/**
 * Gradients the tactile variants paint their icons with. Mount once near the root.
 * Colours come from --sheen-* so they follow the theme.
 */
function ButtonDefs() {
  return (
    <svg aria-hidden="true" width="0" height="0" className="pointer-events-none absolute">
      <defs>
        <linearGradient id="ui-sheen" gradientUnits="userSpaceOnUse" x1="0" y1="2" x2="0" y2="18">
          <stop offset="0" style={{ stopColor: "var(--sheen-from)" }} />
          <stop offset="1" style={{ stopColor: "var(--sheen-to)" }} />
        </linearGradient>
        <linearGradient id="ui-sheen-inverse" gradientUnits="userSpaceOnUse" x1="0" y1="2" x2="0" y2="18">
          <stop offset="0" style={{ stopColor: "var(--sheen-inverse-from)" }} />
          <stop offset="1" style={{ stopColor: "var(--sheen-inverse-to)" }} />
        </linearGradient>
      </defs>
    </svg>
  )
}

export { Button, ButtonDefs, buttonVariants }
