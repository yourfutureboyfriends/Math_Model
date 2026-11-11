/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        /* Bloomberg Terminal Design System — Institutional */
        bg: 'rgb(var(--c-bg) / <alpha-value>)',
        'surface-1': 'rgb(var(--c-surface-1) / <alpha-value>)',
        'surface-2': 'rgb(var(--c-surface-2) / <alpha-value>)',
        'surface-3': 'rgb(var(--c-surface-3) / <alpha-value>)',
        'surface-4': 'rgb(var(--c-surface-4) / <alpha-value>)',
        border: 'rgb(var(--c-border) / <alpha-value>)',
        'border-subtle': 'rgb(var(--c-border-subtle) / <alpha-value>)',
        'border-strong': 'rgb(var(--c-border-strong) / <alpha-value>)',

        /* Text hierarchy */
        'text-primary': 'rgb(var(--c-text-primary) / <alpha-value>)',
        'text-secondary': 'rgb(var(--c-text-secondary) / <alpha-value>)',
        'text-tertiary': 'rgb(var(--c-text-tertiary) / <alpha-value>)',
        'text-inverse': 'rgb(var(--c-text-inverse) / <alpha-value>)',

        /* Bloomberg orange — primary terminal accent */
        bloomberg: 'rgb(var(--c-bloomberg) / <alpha-value>)',
        nav: 'rgb(var(--c-nav) / <alpha-value>)',
        'bloomberg-dim': 'rgb(var(--c-bloomberg) / 0.15)',      /* follow the accent (a fund's brand can set it) */
        'bloomberg-muted': 'rgb(var(--c-bloomberg) / 0.08)',
        'bloomberg-border': 'rgb(var(--c-bloomberg) / 0.30)',

        /* Teal — secondary action color */
        accent: '#00d4aa',
        'accent-dim': '#00a882',
        'accent-muted': 'rgba(0, 212, 170, 0.10)',
        'accent-border': 'rgba(0, 212, 170, 0.25)',

        /* Semantic colors (data only) */
        green: 'rgb(var(--c-green) / <alpha-value>)',
        'green-dim': 'rgba(34, 197, 94, 0.12)',
        red: 'rgb(var(--c-red) / <alpha-value>)',
        'red-dim': 'rgba(239, 68, 68, 0.12)',
        amber: 'rgb(var(--c-amber) / <alpha-value>)',
        'amber-dim': 'rgba(245, 158, 11, 0.12)',
        blue: 'rgb(var(--c-blue) / <alpha-value>)',
        'blue-dim': 'rgba(59, 130, 246, 0.12)',
        purple: 'rgb(var(--c-purple) / <alpha-value>)',
        'purple-dim': 'rgba(168, 85, 247, 0.12)',

        /* Legacy aliases for compatibility */
        terminal: {
          bg: '#090c0f',
          card: '#0d1117',
          elevated: '#131920',
          border: '#1e2d3d',
          'border-light': '#151f2e',
          amber: '#00d4aa',
          green: '#22c55e',
          red: '#ef4444',
          blue: '#3b82f6',
        },

        /* Text legacy */
        text: {
          primary: 'rgb(var(--c-text-primary) / <alpha-value>)',
          secondary: 'rgb(var(--c-text-secondary) / <alpha-value>)',
          muted: 'rgb(var(--c-text-tertiary) / <alpha-value>)',
        },

        /* Accent legacy */
        accent: {
          amber: '#00d4aa',
          'amber-dark': '#00a882',
          green: '#22c55e',
          'green-light': '#4ade80',
          red: '#ef4444',
          'red-light': '#f87171',
          blue: '#3b82f6',
          cyan: '#22d3ee',
          purple: '#a855f7',
        },

        /* Regime colors */
        regime: {
          'risk-on': '#22c55e',
          'late-cycle': '#f59e0b',
          'risk-off': '#ef4444',
          recovery: '#3b82f6',
        },
      },

      fontFamily: {
        mono: ['Geist Mono', 'JetBrains Mono', 'Fira Code', 'Consolas', 'Monaco', 'monospace'],
        sans: ['Archivo', 'Inter', 'system-ui', 'sans-serif'],
      },

      fontSize: {
        // Sized for Archivo (smaller x-height than the old Inter): one step up keeps dense views readable.
        '2xs': ['11px', { lineHeight: '1.4' }],
        'xs': ['12px', { lineHeight: '1.45' }],
        'sm': ['13px', { lineHeight: '1.5' }],
        'base': ['14px', { lineHeight: '1.5' }],
        'md': ['15px', { lineHeight: '1.5' }],
        'lg': ['17px', { lineHeight: '1.4' }],
        'xl': ['21px', { lineHeight: '1.3' }],
      },

      spacing: {
        '18': '4.5rem',
        '22': '5.5rem',
        '26': '6.5rem',
        '30': '7.5rem',
      },

      borderRadius: {
        'sm': '2px',
        'md': '4px',
        'lg': '6px',
      },

      animation: {
        'pulse-live': 'pulse-live 4s ease-in-out infinite',
        'fill-bar': 'fill-bar 600ms cubic-bezier(0.16, 1, 0.3, 1) forwards',
        'flash': 'flash 1s ease-in-out',
        'shimmer': 'shimmer 1.5s infinite',
      },

      keyframes: {
        'pulse-live': {
          '0%, 100%': { opacity: '1', transform: 'scale(1)' },
          '50%': { opacity: '0.5', transform: 'scale(0.85)' },
        },
        'fill-bar': {
          from: { width: '0' },
        },
        'flash': {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0.5', backgroundColor: 'rgba(0, 212, 170, 0.1)' },
        },
        'shimmer': {
          '0%': { backgroundPosition: '-200% 0' },
          '100%': { backgroundPosition: '200% 0' },
        },
      },

      transitionTimingFunction: {
        'data': 'cubic-bezier(0.16, 1, 0.3, 1)',
      },

      transitionDuration: {
        '400': '400ms',
      },

      boxShadow: {
        'sm': '0 1px 3px rgba(0,0,0,0.4)',
        'md': '0 4px 12px rgba(0,0,0,0.5)',
      },

      /* Layout dimensions */
      height: {
        'topbar': '64px',
      },
      width: {
        'sidebar': '220px',
        'sidebar-collapsed': '48px',
        'detail': '280px',
      },
    },
  },
  plugins: [],
}
