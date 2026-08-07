import { useId, type ComponentProps, type ReactNode } from 'react'

export const inputClass =
  'block w-full min-h-10 rounded-sm border border-edge bg-paper px-3 py-1.5 text-ink placeholder:text-muted'

interface FieldProps extends ComponentProps<'input'> {
  label: string
  hint?: ReactNode
  error?: string | null
}

export function Field({ label, hint, error, className = '', ...props }: FieldProps) {
  const id = useId()
  const described = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(' ')
  return (
    <div className={className}>
      <label htmlFor={id} className="font-medium">
        {label}
      </label>
      {hint && (
        <p id={`${id}-hint`} className="text-sm text-muted">
          {hint}
        </p>
      )}
      <input
        {...props}
        id={id}
        className={`${inputClass} mt-1`}
        aria-describedby={described || undefined}
        aria-invalid={error ? true : undefined}
      />
      {error && (
        <p id={`${id}-error`} role="alert" className="mt-1 text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
