/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['./src/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Inter"', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'sans-serif'],
      },
      colors: {
        // Surfaces
        canvas: 'var(--canvas)',
        surface: 'var(--surface)',
        sunken: 'var(--sunken)',
        // Borders
        line: 'var(--line)',
        'line-strong': 'var(--line-strong)',
        // Text
        ink: 'var(--ink)',
        body: 'var(--body)',
        muted: 'var(--muted)',
        faint: 'var(--faint)',
        // Accent
        accent: 'var(--accent)',
        'accent-hover': 'var(--accent-hover)',
        'accent-soft': 'var(--accent-soft)',
        'accent-ink': 'var(--accent-ink)',
        // Semantic
        success: 'var(--success)',
        'success-soft': 'var(--success-soft)',
        'success-ink': 'var(--success-ink)',
        danger: 'var(--danger)',
        'danger-soft': 'var(--danger-soft)',
        'danger-ink': 'var(--danger-ink)',
        warning: 'var(--warning)',
        'warning-soft': 'var(--warning-soft)',
        'warning-ink': 'var(--warning-ink)',
      },
      boxShadow: {
        xs: '0 1px 2px oklch(0.2 0.02 270 / 0.05)',
        sm: '0 1px 3px oklch(0.2 0.02 270 / 0.06), 0 1px 2px oklch(0.2 0.02 270 / 0.04)',
        md: '0 4px 12px oklch(0.2 0.02 270 / 0.07), 0 2px 4px oklch(0.2 0.02 270 / 0.04)',
        lg: '0 12px 32px oklch(0.2 0.02 270 / 0.10), 0 4px 8px oklch(0.2 0.02 270 / 0.05)',
        focus: '0 0 0 3px var(--accent-soft)',
      },
      borderRadius: {
        DEFAULT: '8px',
        md: '8px',
        lg: '10px',
        xl: '12px',
      },
      transitionTimingFunction: {
        'out-quart': 'cubic-bezier(0.22, 1, 0.36, 1)',
      },
      animation: {
        'fade-in': 'fadeIn 0.2s cubic-bezier(0.22, 1, 0.36, 1)',
        'slide-up': 'slideUp 0.24s cubic-bezier(0.22, 1, 0.36, 1)',
      },
      keyframes: {
        fadeIn: { from: { opacity: 0 }, to: { opacity: 1 } },
        slideUp: { from: { opacity: 0, transform: 'translateY(6px)' }, to: { opacity: 1, transform: 'translateY(0)' } },
      },
    },
  },
  plugins: [],
};
