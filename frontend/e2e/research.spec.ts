import { expect, test, type Page } from '@playwright/test'

const QUESTION = "Why did Infosys's operating cash flow fall in FY2023 while revenue grew?"
const steps = (page: Page) => page.locator('[data-seq]').evaluateAll((all) => all.map((e) => Number(e.getAttribute('data-seq'))))

async function ask(page: Page) {
  await page.goto('/')
  await page.getByRole('button', { name: QUESTION }).click()
  await page.getByRole('button', { name: 'Start research' }).click()
  await expect(page).toHaveURL(/\/run\//)
}

test('ask, watch a replan, open the report and a citation', async ({ page }) => {
  await ask(page)
  const replan = page.locator('[data-type=replan]')
  await expect(replan).toContainText('Revenue grew while operating cash flow fell', { timeout: 20_000 })
  await expect(page.getByText(/Selected/).first()).toBeVisible({ timeout: 20_000 })
  await page.getByRole('link', { name: 'Open the report' }).click({ timeout: 20_000 })

  await expect(page.getByText('₹22,467 crore').first()).toBeVisible()
  await expect(page.getByText('Research output, not investment advice.')).toBeVisible()
  await page.getByRole('button', { name: 'Open source 1', exact: true }).first().click()
  const panel = page.getByRole('complementary', { name: 'Evidence' })
  await expect(panel).toContainText('₹23,885 crore')
  await expect(panel.getByRole('link', { name: /Open the original at page/ })).toHaveAttribute('href', /infosys\.com.*#page=/)
  await page.keyboard.press('Escape')
  await expect(panel).toBeHidden()

  await page.getByRole('link', { name: 'Replay this run' }).click()
  await expect(page.getByText('Replay of a saved run.')).toBeVisible()
  await expect(replan).toBeVisible({ timeout: 20_000 })
})

test('reloading in the middle of a run loses no steps', async ({ page }) => {
  await ask(page)
  await expect(page.locator('[data-type=plan]')).toBeVisible({ timeout: 20_000 })
  const before = await steps(page)
  await page.reload()
  await expect(page.getByRole('link', { name: 'Open the report' })).toBeVisible({ timeout: 20_000 })
  const after = await steps(page)
  expect(after).toEqual([...new Set(after)].sort((a, b) => a - b))
  await page.reload()
  await expect.poll(() => steps(page)).toEqual(after)
  expect(before.length).toBeGreaterThan(0)
  expect(after[0]).toBe(1)
})

test('errors are explained', async ({ page }) => {
  await page.goto('/report/000000000000')
  await expect(page.getByRole('alert')).toContainText('There is no session with this ID')
  await page.route('**/api/options', (r) => r.abort())
  await page.goto('/')
  await expect(page.getByRole('alert')).toContainText('The backend cannot be reached.')
})

test('pick a company from the list, and see what the answer is based on', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Search companies').fill('relia')
  await page.getByRole('button', { name: 'Reliance Industries Limited' }).click()
  await expect(page.getByRole('button', { name: 'Remove Reliance Industries Limited' })).toBeVisible()
  await page.getByRole('textbox').fill('Give an overview for FY2023')
  await page.getByRole('button', { name: 'Start research' }).click()
  await page.getByRole('link', { name: 'Open the report' }).click({ timeout: 20_000 })
  await expect(page.getByRole('list', { name: 'What this answer is based on' }))
    .toContainText('Reliance Industries Limited: Basic figures from Yahoo Finance only, no filing read')
})

test('a question about no covered company is refused with a reason', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('textbox').fill('What was the revenue of Relience Industries?')
  await page.getByRole('button', { name: 'Start research' }).click()
  await expect(page.getByRole('alert')).toContainText('Did you mean Reliance Industries Limited?')
})
