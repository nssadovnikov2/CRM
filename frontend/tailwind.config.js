/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Manrope Variable", "Manrope", "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
      },
      colors: {
        ink: {
          50: "#f5f7f6",
          100: "#e8eeec",
          200: "#cfdcd8",
          300: "#a8c0b9",
          400: "#779c92",
          500: "#557e74",
          600: "#40645c",
          700: "#34504a",
          800: "#2b403c",
          900: "#1b2c29",
          950: "#0f1c1a"
        },
        brand: {
          50: "#eefbf5",
          100: "#d5f5e6",
          200: "#aeead1",
          300: "#79d8b3",
          400: "#40bf8f",
          500: "#1ba476",
          600: "#0f8460",
          700: "#0d6a4f",
          800: "#0e5440",
          900: "#0d4536",
          950: "#05271e"
        },
        sand: {
          50: "#fbf9f5",
          100: "#f5f0e6",
          200: "#e9dfcc"
        }
      },
      boxShadow: {
        card: "0 1px 2px rgba(15, 28, 26, 0.04), 0 8px 24px -12px rgba(15, 28, 26, 0.12)",
        pop: "0 18px 48px -12px rgba(15, 28, 26, 0.28)"
      },
      keyframes: {
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
        "slide-in": { from: { transform: "translateX(24px)", opacity: "0" }, to: { transform: "translateX(0)", opacity: "1" } },
        "scale-in": { from: { transform: "scale(0.97)", opacity: "0" }, to: { transform: "scale(1)", opacity: "1" } }
      },
      animation: {
        "fade-in": "fade-in 160ms ease-out",
        "slide-in": "slide-in 220ms cubic-bezier(0.22, 1, 0.36, 1)",
        "scale-in": "scale-in 160ms ease-out"
      }
    }
  },
  plugins: []
};
