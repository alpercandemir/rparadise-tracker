import { capture, expect, test } from './fixtures.js'

test('On air shows each mix and substitutes missing and undecodable covers', async ({ page }) => {
    await page.goto('/#/')
    const headline = page.getByRole('heading', { level: 1 })
    await expect(headline.getByRole('button')).toHaveText(['Drift', 'Still', 'Orbit'])
    await expect(page.getByRole('article')).toHaveCount(3)
    await expect(page.getByRole('list', { name: /Last 45 minutes/ })).toHaveCount(3)
    await expect(page.getByRole('article', { name: 'Main Mix' }).getByRole('img', { name: 'North cover' })).toBeVisible()
    await expect(page.getByRole('article', { name: 'Mellow Mix' }).getByRole('img')).toHaveAccessibleName('Artwork unavailable for Amber')
    await expect(page.getByRole('article', { name: 'RockIt!' }).getByRole('img')).toHaveAccessibleName('Artwork unavailable for Sky')
    await expect(page.getByRole('heading', { name: /2 songs this tracker heard/ })).toBeVisible()
    for (const mix of ['Main Mix', 'Mellow Mix', 'RockIt!']) {
        await expect(page.getByRole('article', { name: mix })).toHaveCSS('opacity', '1')
    }
    await expect(page.getByRole('heading', { name: 'Most played' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Everything heard so far' })).toBeVisible()
    await capture(page, 'on-air')
})

test('keyboard opens a ranked song, restores focus on Escape and selects a decade', async ({ page }) => {
    await page.goto('/')
    const first = page.getByRole('button', { name: /^1\. Drift/ })
    await page.getByRole('region', { name: /songs this tracker heard/ }).getByRole('button').last().focus()
    await page.keyboard.press('Tab')
    await expect(first).toBeFocused()
    await page.keyboard.press('Enter')
    const dialog = page.getByRole('dialog', { name: 'Drift' })
    await expect(dialog.getByRole('button', { name: 'Close song details' })).toBeFocused()
    await page.keyboard.press('Tab')
    await expect(dialog.getByRole('link').first()).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(first).toBeFocused()
    const decade = page.getByRole('button', { name: '90s: 29 tracks' })
    await page.getByRole('region', { name: 'Most played' }).getByRole('button').last().focus()
    await page.keyboard.press('Tab')
    await expect(decade).toBeFocused()
    await page.keyboard.press('Space')
    await expect(decade).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByRole('region', { name: /90s · 29/ })).toContainText('Orbit')
})

test('polls current songs only and refreshes just the changed log without closing details', async ({ page, radio }) => {
    await page.goto('/')
    await expect(page.getByRole('heading', { name: /2 songs this tracker heard/ })).toBeVisible()
    const initial = radio.requests.map(url => url.pathname)
    expect(initial.sort()).toEqual([
        '/api/songs/current', '/api/songs/dashboard', '/api/songs/library', '/api/songs/most-played',
        '/api/records/plays', '/api/records/plays', '/api/records/plays'
    ].sort())
    const afterLoad = () => radio.requests.slice(initial.length).map(url => url.pathname)
    await page.clock.fastForward(30000)
    await expect.poll(afterLoad).toEqual(['/api/songs/current'])
    await page.getByRole('heading', { level: 1 }).getByRole('button', { name: /Drift/ }).click()
    const dialog = page.getByRole('dialog')
    await expect(dialog.getByRole('link', { name: /Open on Radio Paradise/ })).toBeVisible()
    expect(afterLoad()).toEqual(['/api/songs/current', '/api/songs/11'])

    const beforeChange = radio.requests.length
    radio.current[1] = radio.nextMellow
    await page.clock.fastForward(30000)
    await expect(page.locator('article[aria-label="Mellow Mix"] img')).toBeVisible()
    await expect(page.locator('ol[aria-label*="Mellow"]')).toContainText('Echo 03')
    const changed = radio.requests.slice(beforeChange)
    expect(changed.map(url => url.pathname)).toEqual(['/api/songs/current', '/api/records/plays'])
    expect(changed[1].searchParams.get('channel')).toBe('1')
    await expect(dialog).toHaveAccessibleName('Drift')
    await test.info().attach('On air requests', {
        body: radio.requests.map(url => url.pathname + url.search).join('\n'),
        contentType: 'text/plain'
    })
})
