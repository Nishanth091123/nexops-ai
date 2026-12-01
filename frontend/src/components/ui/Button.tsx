import type { ButtonHTMLAttributes } from 'react'
import { cn } from '../../lib/cn'

const variants = {
  primary: 'bg-primary-strong text-white hover:bg-primary',
  secondary: 'border border-border bg-surface-2 text-text hover:bg-border',
  ghost: 'text-text-muted hover:bg-surface-2 hover:text-text',
  ai: 'bg-ai-strong text-white hover:bg-ai',
  danger: 'bg-danger/90 text-white hover:bg-danger',
} as const

const sizes = { sm: 'h-8 px-3', md: 'h-9 px-4', lg: 'h-10 px-5' } as const

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: keyof typeof variants
  size?: keyof typeof sizes
}

export function Button({ variant = 'primary', size = 'md', className, type = 'button', ...props }: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        'inline-flex items-center justify-center gap-2 rounded-control font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50',
        variants[variant],
        sizes[size],
        className,
      )}
      {...props}
    />
  )
}
