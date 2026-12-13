/** @type {import('tailwindcss').Config} */
// ScreenKit palette. Brand blue #00A7CE is sampled from the logo. Text on brand-500 fails contrast, so buttons
// and links use brand-600 or darker. Neutrals are a blue-tinted slate ("ink") to sit well with the logo.
module.exports = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}", "./lib/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // The page background behind the white cards: a pale tint of the brand blue.
        page: "#D9EDF3",
        brand: {
          50: "#E8F8FC", 100: "#C8EEF8", 200: "#97DEF1", 300: "#5DCBE6", 400: "#22B8DB",
          500: "#00A7CE", 600: "#0088AB", 700: "#006C89", 800: "#00566E", 900: "#00404F",
        },
        ink: {
          50: "#F6F9FB", 100: "#EDF2F5", 200: "#D9E3E8", 300: "#B7C6CF", 400: "#8AA2AF",
          500: "#5B7A8A", 600: "#35596A", 700: "#1F4150", 800: "#12303D", 900: "#0B2530",
        },
      },
      // Comfortable reading sizes: the small text sizes are one step larger than Tailwind's defaults (xs 13px, sm 15px, before the page scale below).
      fontSize: { xs: ["0.8125rem", { lineHeight: "1.15rem" }], sm: ["0.9375rem", { lineHeight: "1.4rem" }] },
      fontFamily: {
        sans: ['var(--font-inter)', 'ui-sans-serif', 'system-ui', '-apple-system', '"Segoe UI"', 'Roboto', '"Helvetica Neue"', 'Arial', 'sans-serif'],
        label: ['var(--font-plex-mono)', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
      boxShadow: {
        card: "0 1px 2px rgba(11,37,48,0.06), 0 4px 16px rgba(11,37,48,0.06)",
        lift: "0 2px 4px rgba(11,37,48,0.08), 0 12px 32px rgba(11,37,48,0.12)",
      },
      keyframes: {
        pulseRing: { "0%": { transform: "scale(0.9)", opacity: "0.7" }, "100%": { transform: "scale(2.2)", opacity: "0" } },
        floaty: { "0%,100%": { transform: "translateY(0)" }, "50%": { transform: "translateY(-8px)" } },
      },
      animation: { pulseRing: "pulseRing 1.6s ease-out infinite", floaty: "floaty 6s ease-in-out infinite" },
    },
  },
  plugins: [],
};
