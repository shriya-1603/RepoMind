import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from 'tailwindcss'
import autoprefixer from 'autoprefixer'
import path from 'path'

// Proxy API calls to the backend, but let full page loads (e.g. refreshing /graph
// or /users/...) fall through to the SPA so client-side routes still work.
const backend = {
  target: 'http://localhost:8000',
  changeOrigin: true,
  bypass: (req: { headers: { accept?: string }; url?: string }) =>
    req.headers.accept?.includes('text/html') ? '/index.html' : undefined,
}

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [
    react(),
  ],
  css: {
    postcss: {
      plugins: [
        tailwindcss,
        autoprefixer,
      ],
    },
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5174,
    proxy: {
      '/auth': backend,
      '/users': backend,
      '/analyze-repo': backend,
      '/analyze-local': backend,
      '/analysis-status': backend,
      '/repo-summary': backend,
      '/repository-summary-real': backend,
      '/repositories': backend,
      '/graph-real': backend,
      '/graph': backend,
      '/impact-analysis-real': backend,
      '/impact-analysis': backend,
      '/semantic-search-real': backend,
      '/semantic-search': backend,
      '/change-simulation-real': backend,
      '/change-simulation': backend,
      '/repository-activity': backend,
    },
  },
})
