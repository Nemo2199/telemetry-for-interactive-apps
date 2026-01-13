/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./index.html",            // для классов прямо в HTML
    "./src/**/*.{js,ts,jsx,tsx}" // для всех компонентов
  ],
  theme: {
    extend: {},
  },
  plugins: [],
}
