import { defineConfig } from '@playwright/test'

const baseURL = 'http://127.0.0.1:4173'

export default defineConfig({
    testDir: './e2e',
    outputDir: '../target/playwright/results',
    reporter: [
        ['list'],
        ['html', { outputFolder: '../target/playwright/report', open: 'never' }]
    ],
    use: {
        baseURL,
        browserName: 'chromium',
        viewport: { width: 1280, height: 900 },
        timezoneId: 'America/New_York',
        locale: 'en-US',
        reducedMotion: 'reduce',
        serviceWorkers: 'block',
        screenshot: 'only-on-failure',
        trace: 'retain-on-failure'
    },
    webServer: {
        command: 'npm run build && npm run preview -- --host 127.0.0.1 --port 4173 --strictPort',
        url: baseURL,
        reuseExistingServer: false
    }
})
