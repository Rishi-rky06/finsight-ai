import { expect, test } from '@playwright/test'

test('scan, investigate the heaviest warning, and find the case again', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Scan all companies' }).click()
  await page.getByRole('button', { name: 'Investigate Titan Company Limited: Profit up, cash flow down' }).click({ timeout: 30_000 })
  await expect(page).toHaveURL(/\/run\//)
  await expect(page.getByRole('heading', { name: /Why did Titan Company's operating cash flow fall in FY2023/ })).toBeVisible()
  await page.getByRole('link', { name: 'Open the report' }).click({ timeout: 20_000 })
  const tests = page.locator('section', { hasText: 'Explanations tested against the figures' })
  await expect(tests).toContainText('Fits the figuresMore money was tied up in inventory')
  await expect(tests).toContainText('Ruled out by the figuresCustomers paid more slowly')

  await page.goto('/company/titan')
  await expect(page.getByRole('link', { name: 'Open the case' })).toBeVisible()
  await page.getByRole('button', { name: 'Watch' }).click()
  await expect(page.getByRole('button', { name: 'Stop watching' })).toBeVisible()
  await page.goto('/warnings?watched=1')
  await expect(page.getByRole('link', { name: 'Titan Company Limited' })).toBeVisible()
})

test('a question about all companies opens the filtered list', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: "Which companies' profits are growing while their cash flow is falling?" }).click()
  await page.getByRole('button', { name: 'Start research' }).click()
  await expect(page).toHaveURL(/\/warnings\?rule=/)
  await expect(page.getByLabel('Warning', { exact: true })).toHaveValue('profit_up_cash_down,weak_cash_conversion')
  await expect(page.getByRole('link', { name: 'Titan Company Limited' })).toBeVisible()
  await page.getByLabel('Industry').selectOption({ index: 1 })
  await expect(page.getByText('No company matches')).toBeVisible()
})
