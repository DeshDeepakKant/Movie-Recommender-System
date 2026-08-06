import type { ComponentProps } from 'react'

const VARIANTS = {
  primary: 'border-pen bg-pen text-on-pen hover:border-pen-strong hover:bg-pen-strong',
  secondary: 'border-edge bg-paper text-ink hover:border-pen hover:text-pen',
  danger: 'border-danger bg-danger text-paper hover:opacity-90',
}

export const buttonClass = (variant: keyof typeof VARIANTS = 'secondary') =>
  `inline-flex min-h-10 items-center justify-center rounded-sm border px-4 py-1.5 font-medium transition-colors aria-disabled:cursor-not-allowed aria-disabled:opacity-60 ${VARIANTS[variant]}`

interface ButtonProps extends Omit<ComponentProps<'button'>, 'disabled'> {
  variant?: keyof typeof VARIANTS
  /** Blocks clicks but keeps keyboard focus, which `disabled` would drop. */
  busy?: boolean
}

export function Button({
  variant,
  busy = false,
  type = 'button',
  className = '',
  onClick,
  ...props
}: ButtonProps) {
  return (
    <button
      {...props}
      type={type}
      aria-disabled={busy || undefined}
      className={`${buttonClass(variant)} ${className}`}
      onClick={(event) => {
        if (busy) event.preventDefault()
        else onClick?.(event)
      }}
    />
  )
}
