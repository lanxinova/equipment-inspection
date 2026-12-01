import { expect, test } from '@playwright/test'

test('predictive calibration workbench shows uncalibrated disclosure and runs Platt calibration and degradation guard', async ({ page }) => {
  await page.goto('/login')
  await page.getByPlaceholder('用户名', { exact: true }).fill('admin')
  await page.getByPlaceholder('密码', { exact: true }).fill('admin123')
  await page.getByRole('button', { name: /^登\s*录$/ }).click()
  await expect(page).toHaveURL(/\/dashboard$/)

  await page.goto('/predictive')
  await expect(page.getByText('HEURISTIC_UNCALIBRATED')).toBeVisible()
  const workbench = page.getByTestId('predictive-calibration-workbench')
  await expect(workbench).toBeVisible()

  await workbench.getByRole('button', { name: /合成验证集演练/ }).click()
  await expect(workbench.getByText('已通过时间留出校准')).toBeVisible()
  await expect(workbench.getByText('Platt 逻辑回归校准')).toBeVisible()
  await expect(workbench.getByText('分箱可靠性曲线（Reliability Diagram）')).toBeVisible()

  await workbench.getByRole('button', { name: /小样本退化演练/ }).click()
  await expect(workbench.getByText('样本不足，触发退化保护')).toBeVisible()

  await workbench.getByRole('button', { name: /非单调拒收演练/ }).click()
  await expect(workbench.getByText('校准未达标，已回退排序模式')).toBeVisible()
})
