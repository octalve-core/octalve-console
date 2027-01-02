import type { Config } from "tailwindcss";
import defaultTheme from "tailwindcss/defaultTheme";

const config: Config = {
  content: [
    // Batch 8: one TypeScript Tailwind configuration. Keep historical feature
    // globs to preserve prior regression contracts; the catch-all covers every view.
    "./src/features/support/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/features/staff/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/features/admin/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      // Typography authority: octalve-cloud public main (5be66c1).
      // Use the same Inter stack and unmodified standard Tailwind scales.
      fontFamily: {
        sans: ["var(--font-inter)", ...defaultTheme.fontFamily.sans],
        console: ["var(--font-inter)", ...defaultTheme.fontFamily.sans],
      },
      // Compatibility aliases use standard public-site size/leading/tracking tokens.
      fontSize: {
        "console-caption": defaultTheme.fontSize.xs,
        "console-body": defaultTheme.fontSize.sm,
        "console-section": ["1.125rem", { lineHeight: "1.75rem", letterSpacing: defaultTheme.letterSpacing.tight }],
        "console-page": ["1.5rem", { lineHeight: "2rem", letterSpacing: defaultTheme.letterSpacing.tight }],
      },
      // Opt-in premium layout tokens. Existing utility scales and route sizing
      // stay untouched until authenticated visual parity qualifies migration.
      spacing: {
        "page-gutter": "clamp(1rem, 2vw, 2rem)",
        "section": "2rem",
        "section-lg": "3rem",
      },
      maxWidth: {
        "console-content": "97.5rem",
        "console-reading": "48rem",
      },
      borderRadius: {
        "console-card": "1.5rem",
        "console-control": "0.875rem",
      },
      colors: {
        "octalve-blue": "#0064E0",
        "cloud-blue": "#0064E0",
        console: {
          primary: "var(--console-primary, #0064E0)",
          hover: "#0052B8",
          ink: "#071425",
          muted: "#64748B",
          sidebar: "#000A16",
          canvas: "var(--console-canvas, #F8FAFC)",
          line: "#E5EBF3",
        },
      },
      boxShadow: {
        "soft": "0 18px 60px rgba(15, 23, 42, 0.08)",
        "console-surface": "0 1px 3px rgba(15,23,42,.04), 0 4px 12px rgba(15,23,42,.045)",
      },
    },
  },
  // Preserve core brand tokens in generated CSS even when a route is lazy-loaded.
  safelist: ["bg-console-primary", "text-console-ink", "border-console-line", "min-h-36"],
  plugins: [],
};

export default config;
