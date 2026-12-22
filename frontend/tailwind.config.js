/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{vue,ts}'],
  theme: {
    extend: {
      colors: {
        brand: '#2563eb',
        canvas: '#f5f6f8',
        line: '#e5e7eb',
      },
      borderRadius: {
        card: '10px',
      },
    },
  },
  corePlugins: {
    preflight: false,
  },
  plugins: [],
}
