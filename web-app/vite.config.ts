import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  base: '/',
  server: {
    port: 5173,
    proxy: {
      '/health': 'http://127.0.0.1:8765',
      '/settings': 'http://127.0.0.1:8765',
      '/sessions': 'http://127.0.0.1:8765',
      '/providers': 'http://127.0.0.1:8765',
      '/models': 'http://127.0.0.1:8765',
      '/extensions': 'http://127.0.0.1:8765',
      '/adaptation': 'http://127.0.0.1:8765',
      '/reload': 'http://127.0.0.1:8765',
      '/runs': 'http://127.0.0.1:8765',
      '/events': 'http://127.0.0.1:8765',
      '/workspace': 'http://127.0.0.1:8765',
      '/files': 'http://127.0.0.1:8765',
      '/automations': 'http://127.0.0.1:8765',
      '/subagents': 'http://127.0.0.1:8765',
      '/browser': { target: 'http://127.0.0.1:8765', ws: true },
      '/commands': 'http://127.0.0.1:8765',
      '/questions': 'http://127.0.0.1:8765',
      '/approvals': 'http://127.0.0.1:8765',
      '/connectors': 'http://127.0.0.1:8765',
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: 'lucide-icons', test: /node_modules[\\/]lucide-react/ },
            { name: 'mermaid-vendor', test: /node_modules[\\/](mermaid|cytoscape|dagre|elkjs|d3)/ },
          ],
        },
      },
    },
  },
});
