import { capture, expect, test } from './fixtures.js'

async function expectPageFits(page) {
    await expect.poll(() => page.evaluate(() =>
        document.documentElement.scrollWidth - document.documentElement.clientWidth
    ), { message: 'No horizontal page overflow' }).toBeLessThanOrEqual(0)
}

for (const width of [390, 320]) {
    test('mix navigation, song details and Records fit at ' + width + 'px', async ({ page }) => {
        await page.setViewportSize({ width, height: 844 })
        await page.goto('/')
        const switcher = page.getByRole('group', { name: 'Choose a mix' })
        for (const [mix, title] of [['Main', 'Drift'], ['Mellow', 'Still'], ['RockIt!', 'Orbit']]) {
            const button = switcher.getByRole('button', { name: mix })
            await button.click()
            await expect(button).toHaveAttribute('aria-pressed', 'true')
            await expect(page.getByRole('article')).toHaveCount(1)
            await expect(page.getByRole('article')).toContainText(title)
            await expect(page.getByRole('list', { name: /Last 45 minutes/ })).toContainText(title)
            await expectPageFits(page)
        }
        await capture(page, 'guide-' + width)
        await page.getByRole('article').getByRole('button', { name: 'Orbit', exact: true }).click()
        const dialog = page.getByRole('dialog', { name: 'Orbit' })
        await expect(dialog.getByRole('link', { name: /Open on Radio Paradise/ })).toBeVisible()
        await expect(dialog.getByRole('button', { name: 'Close song details' })).toBeInViewport()
        expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
        await dialog.getByRole('button', { name: 'Close song details' }).click()
        await page.getByRole('link', { name: 'Records', exact: true }).click()
        await expect(page.getByText('1–25 of 29 tracks')).toBeVisible()
        await expectPageFits(page)
        await page.getByRole('tab', { name: 'Playback history' }).click()
        await expect(page.getByText('1–5 of 5 plays')).toBeVisible()
        const scroller = page.getByLabel('Records table, scroll sideways for more columns')
        await expect(page.getByRole('table', { name: /Playback history/ })).toBeVisible()
        await expectPageFits(page)
        await capture(page, 'history-' + width)
        await expect(scroller).toHaveCSS('overflow-x', 'auto')
        await scroller.press('ArrowRight')
        await expect.poll(() => scroller.evaluate(element => element.scrollLeft)).toBeGreaterThan(0)
        await expectPageFits(page)
    })
}
