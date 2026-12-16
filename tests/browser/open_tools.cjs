// Exercise the same disclosure control used by keyboard and pointer users.
module.exports = async function openTools(page, title) {
  const summary = page.locator('summary:visible').filter({hasText:title})
  await summary.waitFor()
  if (!await summary.evaluate(node=>node.parentElement.open)) await summary.click()
}
