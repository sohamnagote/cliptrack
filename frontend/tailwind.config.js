/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "Segoe UI", "system-ui", "-apple-system", "sans-serif"],
      },
      colors: {
        accent: {
          DEFAULT: "#22D3EE",
          soft: "rgba(34, 211, 238, 0.16)",
        },
      },
      borderRadius: {
        glass: "22px",
      },
    },
  },
  plugins: [],
};
