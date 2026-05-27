import { cn } from '../../lib/utils';

const variants = {
  primary: 'bg-accent text-white hover:bg-accent-hover shadow-xs',
  secondary: 'bg-surface text-ink border border-line hover:bg-sunken hover:border-line-strong',
  ghost: 'bg-transparent text-muted hover:bg-sunken hover:text-ink',
  destructive: 'bg-danger text-white hover:brightness-95 shadow-xs',
  success: 'bg-success text-white hover:brightness-95 shadow-xs',
  // back-compat aliases
  default: 'bg-surface text-ink border border-line hover:bg-sunken hover:border-line-strong',
  outline: 'bg-transparent text-body border border-line hover:bg-sunken hover:text-ink',
};

const sizes = {
  sm: 'h-8 px-3 text-xs rounded-md gap-1.5',
  md: 'h-9 px-4 text-sm rounded-lg gap-2',
  lg: 'h-10 px-5 text-sm rounded-lg gap-2',
  icon: 'h-9 w-9 rounded-lg',
};

export function Button({ variant = 'primary', size = 'md', className, disabled, children, ...props }) {
  return (
    <button
      className={cn(
        'inline-flex items-center justify-center font-medium transition-all duration-150 ease-out-quart',
        'focus-visible:outline-none focus-visible:shadow-focus',
        'disabled:pointer-events-none disabled:opacity-50',
        'cursor-pointer select-none',
        variants[variant] || variants.primary,
        sizes[size],
        className
      )}
      disabled={disabled}
      {...props}
    >
      {children}
    </button>
  );
}
