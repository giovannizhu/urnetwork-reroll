import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "cn"
import { Slot } from "radix-ui"

const buttonVariants = cva(
  "group/button inline-flex shrink-0 items-center justify-center rounded-lg border border-transparent bg-clip-padding text-sm font-medium whitespace-nowrap transition-colors outline-none select-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 active:not-aria-[haspopup]:translate-y-px disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-primary/85",
        outline:
          "border-border bg-background hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground dark:border-input dark:bg-input/30 dark:hover:bg-input/50",
        secondary:
          "bg-secondary text-secondary-foreground hover:bg-[color-mix(in_oklch,var(--secondary),var(--foreground)_5%)] aria-expanded:bg-secondary aria-expanded:text-secondary-foreground",
        ghost:
          "hover:bg-muted hover:text-foreground aria-expanded:bg-muted aria-expanded:text-foreground dark:hover:bg-muted/50",
        destructive:
          "bg-destructive text-destructive-foreground shadow-xs hover:bg-destructive/90 focus-visible:border-destructive focus-visible:ring-destructive/30 dark:border-status-fail-border/70 dark:bg-[oklch(0.515_0.205_25)] dark:text-destructive-foreground dark:hover:bg-[oklch(0.565_0.212_25)] dark:focus-visible:ring-destructive/45",
        link: "text-primary underline-offset-4 hover:underline",
      },
      size: {
        default:
          "min-h-11 gap-1.5 px-3 py-2 sm:min-h-8 sm:h-8 sm:px-2.5 sm:py-0 has-data-[icon=inline-end]:pr-2.5 sm:has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2.5 sm:has-data-[icon=inline-start]:pl-2",
        xs: "min-h-8 gap-1 rounded-[min(var(--radius-md),10px)] px-2 text-xs sm:min-h-6 sm:h-6 in-data-[slot=button-group]:rounded-lg has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-1.5 [&_svg:not([class*='size-'])]:size-3",
        sm: "min-h-10 gap-1 rounded-[min(var(--radius-md),12px)] px-3 py-1.5 text-[0.8rem] sm:min-h-7 sm:h-7 sm:px-2.5 sm:py-0 in-data-[slot=button-group]:rounded-lg has-data-[icon=inline-end]:pr-2 sm:has-data-[icon=inline-end]:pr-1.5 has-data-[icon=inline-start]:pl-2 sm:has-data-[icon=inline-start]:pl-1.5 [&_svg:not([class*='size-'])]:size-3.5",
        lg: "min-h-11 gap-1.5 px-3.5 py-2 sm:min-h-9 sm:h-9 sm:px-3 sm:py-0 has-data-[icon=inline-end]:pr-2.5 sm:has-data-[icon=inline-end]:pr-2 has-data-[icon=inline-start]:pl-2.5 sm:has-data-[icon=inline-start]:pl-2",
        icon: "size-11 sm:size-8",
        "icon-xs":
          "size-8 rounded-[min(var(--radius-md),10px)] sm:size-6 in-data-[slot=button-group]:rounded-lg [&_svg:not([class*='size-'])]:size-3",
        "icon-sm":
          "size-10 rounded-[min(var(--radius-md),12px)] sm:size-7 in-data-[slot=button-group]:rounded-lg",
        "icon-lg": "size-11 sm:size-9",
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
  asChild = false,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean
  }) {
  const Comp = asChild ? Slot.Root : "button"

  return (
    <Comp
      data-slot="button"
      data-variant={variant}
      data-size={size}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
}

export { Button, buttonVariants }
