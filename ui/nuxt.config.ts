import Aura from '@primeuix/themes/aura'

// Single-page app. In development the API is proxied to the engine on :8765;
// in production FastAPI serves the generated files (.output/public) itself.
export default defineNuxtConfig({
  ssr: false,
  compatibilityDate: '2025-01-01',
  devtools: { enabled: false },
  modules: ['@primevue/nuxt-module'],
  components: [{ path: '~/components', pathPrefix: false }],
  css: ['primeicons/primeicons.css', 'dockview-vue/dist/styles/dockview.css', '~/assets/main.css'],
  primevue: {
    options: {
      ripple: false,
      theme: { preset: Aura, options: { darkModeSelector: '.app-dark', cssLayer: false } },
    },
  },
  app: {
    head: {
      title: 'Coco',
      meta: [{ name: 'viewport', content: 'width=device-width, initial-scale=1' }, { name: 'theme-color', content: '#059669' }],
      link: [{ rel: 'icon', type: 'image/svg+xml', href: '/favicon.svg' }],
    },
  },
  nitro: {
    devProxy: {
      '/api': { target: 'http://127.0.0.1:8765/api', changeOrigin: true },
    },
  } as Record<string, unknown>,
  typescript: { strict: true },
})
