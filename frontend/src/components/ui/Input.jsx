import { cn } from '../../lib/utils';

export function Input({ className, label, error, ...props }) {
  return (
    <div className="flex flex-col gap-1.5">
      {label && <label className="text-sm font-medium text-body">{label}</label>}
      <input
        className={cn(
          'h-9 w-full rounded-lg border border-line bg-sunken px-3 py-2',
          'text-sm text-ink placeholder:text-faint',
          'transition-all duration-150 outline-none',
          'focus:border-accent focus:bg-surface focus:shadow-focus',
          'disabled:cursor-not-allowed disabled:opacity-50',
          error && 'border-danger focus:border-danger focus:shadow-none',
          className
        )}
        {...props}
      />
      {error && <p className="text-xs text-danger-ink">{error}</p>}
    </div>
  );
}
