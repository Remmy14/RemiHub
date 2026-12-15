import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import firebaseBrowserConfig from './src/firebase-browser/firebaseBrowserConfig.json' with { type: 'json' }
import qaFirebaseBrowserConfig from './src/firebase-browser/firebaseBrowserConfig.qa.json' with { type: 'json' }

const requiredFirebaseBrowserConfigKeys = [
  'apiKey',
  'authDomain',
  'projectId',
  'storageBucket',
  'messagingSenderId',
  'appId',
] as const

function validateFirebaseBrowserConfig() {
  const missing = requiredFirebaseBrowserConfigKeys.filter((key) => {
    const value = firebaseBrowserConfig[key]
    return typeof value !== 'string' || value.trim().length === 0
  })

  if (missing.length > 0) {
    throw new Error(
      `Missing Firebase browser configuration keys: ${missing.join(', ')}`,
    )
  }
}

function firebaseBuildModeGuard() {
  return {
    name: 'remihub-firebase-build-mode-guard',
    configResolved(config: { mode: string; env: Record<string, string> }) {
      const projectId = config.env.VITE_FIREBASE_PROJECT_ID ??
        (config.mode === 'qa' ? qaFirebaseBrowserConfig.projectId : firebaseBrowserConfig.projectId)
      if (config.mode === 'qa' && projectId !== "remihub-qa") {
        throw new Error('QA builds require the dedicated QA Firebase project.')
      }
      if (config.mode === 'qa') {
        const keys = {
          VITE_FIREBASE_API_KEY: 'apiKey',
          VITE_FIREBASE_AUTH_DOMAIN: 'authDomain',
          VITE_FIREBASE_PROJECT_ID: 'projectId',
          VITE_FIREBASE_STORAGE_BUCKET: 'storageBucket',
          VITE_FIREBASE_MESSAGING_SENDER_ID: 'messagingSenderId',
          VITE_FIREBASE_APP_ID: 'appId',
        } as const
        for (const [envKey, key] of Object.entries(keys)) {
          if (config.env[envKey] !== undefined && config.env[envKey] !== qaFirebaseBrowserConfig[key]) {
            throw new Error('QA builds require the registered QA Firebase configuration.')
          }
        }
      }
      if (config.mode === 'qa-emulator' && projectId !== 'demo-remihub-qa-poc') {
        throw new Error('The isolated Auth Emulator build requires demo-remihub-qa-poc.')
      }
    },
  }
}

// https://vite.dev/config/
export default defineConfig(() => {
  validateFirebaseBrowserConfig()

  return {
    plugins: [react(), firebaseBuildModeGuard()],
    base: '/',
    server: {
      host: '0.0.0.0',
      port: 5173,
    },
  }
})
