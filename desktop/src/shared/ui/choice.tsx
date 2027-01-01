import { cn } from "@/shared/lib";

/** One of a few, all of them in sight. */
export function Choice<Value extends string>({
  label,
  options,
  value,
  disabled = false,
  onChange,
}: {
  label: string;
  options: readonly { value: Value; label: string }[];
  value: Value;
  disabled?: boolean;
  /** Only for another value than the present one. */
  onChange: (value: Value) => void;
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="grid grid-cols-2 gap-1 rounded-lg bg-surface-sunken p-1"
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={value === option.value}
          disabled={disabled}
          onClick={() => {
            if (value !== option.value) {
              onChange(option.value);
            }
          }}
          className={cn(
            "h-8 rounded-md text-sm outline-none focus-visible:ring-[3px] focus-visible:ring-accent/50 disabled:opacity-50",
            value === option.value
              ? "bg-surface font-medium shadow-sm"
              : "text-ink-muted hover:text-ink",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
