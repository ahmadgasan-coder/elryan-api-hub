import { expect, test, type Page } from '@playwright/test'

const admin = process.env.ENDPOINTS_ADMIN
const password = process.env.ENDPOINTS_PASSWORD
test.skip(!admin || !password, 'Set ENDPOINTS_ADMIN and ENDPOINTS_PASSWORD for the local demo workspace.')

async function signIn(page: Page) {
  await page.goto('/')
  await page.getByLabel('Username').fill(admin!)
  await page.getByLabel('Password').fill(password!)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'API Workspace' })).toBeVisible()
  const endpoint = '/api/personal-environments/'
  const response = await page.request.get(endpoint)
  expect(response.ok()).toBeTruthy()
  const { environments } = await response.json()
  if (!environments.some((profile: { name: string }) => profile.name === 'Browser staging')) {
    const cookies = await page.context().cookies()
    const created = await page.request.post(endpoint, {
      headers: { 'X-CSRFToken': cookies.find(cookie => cookie.name === 'elryan_csrf')!.value },
      data: { name: 'Browser staging', variables: { baseUrl: 'http://mock-api:8050' } },
    })
    expect(created.ok()).toBeTruthy()
    await page.reload()
    await expect(page.getByRole('heading', { name: 'API Workspace' })).toBeVisible()
  }
}

test('runs the seeded Staging GET and POST through the real server', async ({ page }) => {
  const pageErrors: Error[] = []
  page.on('pageerror', error => pageErrors.push(error))
  await signIn(page)
  const collections = page.getByRole('region', { name: 'Collections' })
  await collections.getByRole('button', { name: 'Demo storefront', exact: true }).click()
  await collections.getByRole('button', { name: 'Catalog', exact: true }).click()
  await collections.getByRole('button', { name: 'GET List products' }).click()
  await page.getByLabel('Request environment').selectOption({ label: 'Browser staging' })
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText('200 OK', { exact: true })).toBeVisible()
  await expect(page.getByText('"Everyday headphones"', { exact: true })).toBeVisible()
  await page.getByRole('region', { name: 'Response' }).getByRole('button', { name: 'Headers' }).click()
  await expect(page.getByText('content-type', { exact: true })).toBeVisible()
  await collections.getByRole('button', { name: 'POST Create product' }).click()
  await page.getByLabel('Request environment').selectOption({ label: 'Browser staging' })
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText('201 Created', { exact: true })).toBeVisible()
  await expect(page.getByText('"Travel speaker"', { exact: true })).toBeVisible()
  expect(pageErrors).toEqual([])
})

test('ticket search finds exact references across collections and nested folders', async ({ page }) => {
  await signIn(page)
  const headers = { 'X-CSRFToken': (await page.context().cookies()).find(cookie => cookie.name === 'elryan_csrf')!.value }
  const collections: { id: string; name: string }[] = []
  const ticket = `EL-${Date.now()}`
  try {
    for (const name of ['Orders', 'Warehouse']) {
      const response = await page.request.post('/api/collections/', { headers, data: { name } })
      expect(response.ok()).toBeTruthy()
      collections.push(await response.json())
    }
    const [orders, warehouse] = collections
    const folder = await page.request.post('/api/items/', {
      headers, data: { collection: warehouse.id, kind: 'folder', name: 'Inventory' },
    })
    expect(folder.ok()).toBeTruthy()
    const { id: parent } = await folder.json()
    for (const item of [
      { collection: orders.id, name: 'Read order', definition: { ticket } },
      { collection: warehouse.id, parent, name: 'Reserve stock', definition: { method: 'POST', ticket: `https://tickets.example/browse/${ticket}` } },
      { collection: orders.id, name: 'Unrelated order', definition: { ticket: `${ticket}0` } },
    ]) {
      const response = await page.request.post('/api/items/', { headers, data: { kind: 'request', ...item } })
      expect(response.ok()).toBeTruthy()
    }
    await page.reload()
    const sidebar = page.getByRole('region', { name: 'Collections' })
    const search = sidebar.getByPlaceholder('Find endpoint by ticket ID')
    await search.fill(ticket.slice(3))
    await expect(sidebar.getByText('2 RESULTS')).toBeVisible()
    await search.fill(` ${ticket.toLowerCase()} `)
    await expect(sidebar.getByText('2 RESULTS')).toBeVisible()
    await expect(sidebar.getByRole('button', { name: 'GET Read order Orders' })).toBeVisible()
    await sidebar.getByRole('button', { name: 'POST Reserve stock Warehouse' }).click()
    await expect(page.getByRole('heading', { name: 'Reserve stock' })).toBeVisible()
    await page.getByRole('button', { name: 'Details', exact: true }).click()
    await page.getByLabel('Ticket reference').fill('')
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(sidebar.getByText('1 RESULT', { exact: true })).toBeVisible()
    await sidebar.getByRole('button', { name: 'GET Read order Orders' }).click()
    await expect(page.getByRole('heading', { name: 'Read order' })).toBeVisible()
    await sidebar.getByRole('button', { name: 'Clear search' }).click()
    await expect(search).toHaveValue('')
    await search.fill('reserve stock')
    await expect(sidebar.getByRole('button', { name: 'POST Reserve stock Warehouse' })).toBeVisible()
  } finally {
    for (const { id, name } of collections) {
      await page.request.delete(`/api/collections/${id}/`, { headers, data: { confirm: name } })
    }
  }
})

test('an Admin can invite and delete an Editor who imports and organizes requests', async ({ page, browser }) => {
  await signIn(page)
  await expect(page.getByRole('button', { name: 'Service settings', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'Team access', exact: true }).click()
  await page.getByRole('button', { name: 'Create user', exact: true }).click()
  const username = `editor-${Date.now()}`
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Display name').fill('Browser Editor')
  await page.getByRole('dialog').getByRole('button', { name: 'Create user' }).click()
  const invite = await page.getByLabel('Setup link', { exact: true }).inputValue()
  await page.getByRole('button', { name: 'Done', exact: true }).click()
  const context = await browser.newContext({ permissions: ['clipboard-read', 'clipboard-write'] })
  const editor = await context.newPage()
  try {
    await editor.goto(invite)
    await editor.getByLabel('Password').fill('Browser fixtures can activate 2026!')
    await editor.getByRole('button', { name: 'Activate account' }).click()
    await expect(editor.getByRole('heading', { name: 'API Workspace' })).toBeVisible()
    await expect(editor.getByRole('button', { name: 'Team access', exact: true })).toHaveCount(0)

    await editor.getByRole('button', { name: 'My environments' }).click()
    await editor.getByRole('button', { name: 'New environment' }).click()
    await editor.getByLabel('Environment name').fill('My manual staging')
    await expect(editor.getByRole('dialog').getByRole('combobox')).toHaveCount(0)
    await editor.getByLabel('Key 1', { exact: true }).fill('baseUrl')
    await editor.getByLabel('Value 1', { exact: true }).fill('http://mock-api:8050')
    await editor.getByRole('button', { name: 'Add variable' }).click()
    await editor.getByLabel('Key 2', { exact: true }).fill('locale')
    await editor.getByLabel('Value 2', { exact: true }).fill('ar')
    await editor.getByRole('button', { name: 'Save environment' }).click()
    await expect(editor.getByText('My manual staging', { exact: true })).toBeVisible()
    await editor.getByRole('button', { name: 'Import JSON', exact: true }).click()
    await editor.getByLabel('Postman environment file').setInputFiles({
      name: 'qa.postman_environment.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify({
        name: 'My imported staging', _postman_variable_scope: 'environment',
        values: [
          { key: 'host', value: 'http://mock-api:8050' },
          { key: 'page', value: '2' },
          { key: 'token', value: 'example private value' },
        ],
      })),
    })
    await expect(editor.getByText('Skipped 1 disabled, sensitive, or unsupported entry.')).toBeVisible()
    await expect(editor.getByLabel('Key 1', { exact: true })).toHaveValue('host')
    await expect(editor.getByLabel('Value 1', { exact: true })).toHaveValue('http://mock-api:8050')
    await editor.getByRole('button', { name: 'Save environment' }).click()
    await expect(editor.getByText('My imported staging', { exact: true })).toBeVisible()
    await editor.getByRole('button', { name: 'Edit My imported staging' }).click()
    const pageRow = editor.locator('.environment-variable-row').filter({ has: editor.locator('input[value="page"]') })
    await pageRow.getByRole('textbox', { name: /^Value / }).fill('3')
    await editor.getByRole('button', { name: 'Save environment' }).click()
    await expect(editor.getByRole('dialog')).toHaveCount(0)
    await editor.getByRole('button', { name: 'Workspace', exact: true }).click()

    const name = `Browser import ${username}`
    await editor.getByRole('button', { name: 'Import JSON', exact: true }).click()
    await editor.getByLabel('Postman collection file').setInputFiles({
      name: 'catalog.postman_collection.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify({
        info: { name, schema: 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json' },
        item: [{ name: 'Imported folder', item: [{ name: 'Imported products', request: { url: '{{host}}/api/products', method: 'GET' } }] }],
      })),
    })
    await expect(editor.getByRole('dialog').locator('.preview-stats').getByText('1 request', { exact: true })).toBeVisible()
    await editor.getByRole('button', { name: 'Import collection', exact: true }).click()
    const sidebar = editor.getByRole('region', { name: 'Collections' })
    await sidebar.getByRole('button', { name: 'Imported folder', exact: true }).click()
    const imported = sidebar.getByRole('button', { name: 'GET Imported products' })
    await imported.click()
    await editor.getByLabel('Request environment').selectOption({ label: 'My imported staging' })
    const references = editor.locator('[aria-label="URL variables"]')
    await expect(editor.locator('.request-url-highlight mark')).toHaveText('{{host}}')
    await expect(references).toContainText('http://mock-api:8050')
    const requestPath = editor.getByLabel('Request path')
    await requestPath.fill('/api/products')
    await expect(editor.getByText('Use any variable from your selected environment with {{variableName}}.', { exact: true })).toBeVisible()
    await expect(references).toHaveCount(0)
    await requestPath.fill('{{missing}}/api/products')
    await expect(references).toContainText('Not set for My imported staging')
    await expect(editor.locator('.request-url-highlight mark')).toHaveClass(/missing/)
    await requestPath.fill('{{host}}/api/products')
    await editor.getByRole('button', { name: 'Add row' }).click()
    await editor.getByRole('textbox', { name: 'Parameter 1' }).fill('page')
    await editor.getByRole('textbox', { name: 'Value 1' }).fill('{{page}}')
    await editor.getByRole('button', { name: 'View cURL' }).click()
    const curl = editor.getByRole('textbox', { name: 'cURL command' })
    await expect(curl).toHaveValue(/curl --globoff[\s\S]*--request GET[\s\S]*http:\/\/mock-api:8050\/api\/products\?page=3/)
    await editor.getByRole('button', { name: 'Copy cURL' }).click()
    await expect(editor.getByRole('button', { name: 'Copied', exact: true })).toBeVisible()
    expect(await editor.evaluate(() => navigator.clipboard.readText())).toBe(await curl.inputValue())
    await editor.getByRole('button', { name: 'Done', exact: true }).click()
    await editor.getByRole('button', { name: 'Send request' }).click()
    await expect(editor.getByText('200 OK', { exact: true })).toBeVisible()
    await editor.getByRole('button', { name: 'Details', exact: true }).click()
    await editor.getByLabel('Ticket reference').fill('API-248')
    await editor.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(editor.getByText('Request saved.')).toBeVisible()

    await sidebar.getByRole('button', { name: 'Actions for Imported folder' }).click()
    await sidebar.getByRole('button', { name: 'Add folder', exact: true }).click()
    await editor.getByRole('dialog').getByLabel('Name', { exact: true }).fill('Completed tickets')
    await editor.getByRole('button', { name: 'Create folder', exact: true }).click()
    await sidebar.getByRole('button', { name: 'Actions for Imported products' }).click()
    await sidebar.getByRole('button', { name: 'Move to…', exact: true }).click()
    await editor.getByLabel('Parent folder').selectOption({ label: 'Imported folder / Completed tickets' })
    await editor.getByRole('button', { name: 'Move item', exact: true }).click()
    await expect(editor.getByText('Item moved.')).toBeVisible()

    await sidebar.getByRole('button', { name: 'Actions for Completed tickets' }).click()
    await sidebar.getByRole('button', { name: 'Add request', exact: true }).click()
    await editor.getByRole('dialog').getByLabel('Name', { exact: true }).fill('Catalog health')
    await editor.getByRole('button', { name: 'Create request', exact: true }).click()
    await expect(editor.getByRole('heading', { name: 'Catalog health', exact: true })).toBeVisible()
    await editor.getByLabel('Request path').fill('/health')
    await editor.getByRole('button', { name: 'Save', exact: true }).click()
    await editor.getByLabel('Request environment').selectOption({ label: 'My manual staging' })
    await editor.getByRole('button', { name: 'Send request' }).click()
    await expect(editor.getByText('"healthy"', { exact: true })).toBeVisible()

    await page.getByRole('button', { name: `Delete ${username}`, exact: true }).click()
    await page.getByLabel(`Type “${username}” to confirm`).fill(username)
    await page.getByRole('button', { name: 'Delete user', exact: true }).click()
    await expect(page.getByText(`Deleted ${username}.`)).toBeVisible()
    await editor.reload()
    await expect(editor.getByRole('heading', { name: 'Welcome back' })).toBeVisible()
    await page.getByRole('button', { name: 'Activity log', exact: true }).click()
    await expect(page.getByText('user deleted', { exact: true }).first()).toBeVisible()
  } finally {
    await context.close().catch(() => undefined)
  }
})

test('mobile navigation and request editor fit at 390 pixels with reduced motion', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await signIn(page)
  await page.getByRole('button', { name: 'Show sidebar' }).click()
  const sidebar = page.getByRole('region', { name: 'Collections' })
  await sidebar.getByRole('button', { name: 'Demo storefront', exact: true }).click()
  await sidebar.getByRole('button', { name: 'Catalog', exact: true }).click()
  await sidebar.getByRole('button', { name: 'GET List products' }).click()
  await expect(page.getByRole('heading', { name: 'List products' })).toBeVisible()
  await page.getByLabel('Request environment').selectOption({ label: 'Browser staging' })
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText('200 OK', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('switches theme without disturbing a draft and saves it across browser sessions', async ({ page, browser }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page)
  const toggle = page.getByRole('button', { name: 'Dark mode' })
  const root = page.locator('html')
  if (await toggle.getAttribute('aria-pressed') === 'true') await toggle.click()
  await expect(toggle).toBeEnabled()
  await expect(root).toHaveCSS('background-color', 'rgb(246, 248, 252)')

  await page.getByRole('button', { name: 'Show sidebar' }).click()
  const sidebar = page.getByRole('region', { name: 'Collections' })
  await sidebar.getByRole('button', { name: 'Demo storefront', exact: true }).click()
  await sidebar.getByRole('button', { name: 'Catalog', exact: true }).click()
  await sidebar.getByRole('button', { name: 'GET List products' }).click()
  const path = page.getByLabel('Request path')
  const savedPath = await path.inputValue()
  await path.fill('/unsaved-draft')
  await toggle.focus()
  await page.keyboard.press('Space')
  await expect(toggle).toHaveAttribute('aria-pressed', 'true')
  await expect(toggle).toBeEnabled()
  await expect(toggle).toBeFocused()
  await expect(root).toHaveCSS('background-color', 'rgb(11, 16, 32)')
  await expect(page.locator('.request-bar')).toHaveCSS('background-color', 'rgb(18, 30, 54)')
  await expect(path).toHaveValue('/unsaved-draft')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)

  const context = await browser.newContext()
  try {
    const anotherBrowser = await context.newPage()
    await signIn(anotherBrowser)
    await expect(anotherBrowser.getByRole('button', { name: 'Dark mode' })).toHaveAttribute('aria-pressed', 'true')
    await expect(anotherBrowser.locator('.topbar')).toHaveCSS('background-color', 'rgb(13, 21, 39)')
    await anotherBrowser.getByRole('button', { name: 'Sign out' }).click()
    await expect(anotherBrowser.getByRole('heading', { name: 'Welcome back' })).toBeVisible()
    await expect(anotherBrowser.locator('html')).toHaveCSS('background-color', 'rgb(246, 248, 252)')
  } finally {
    await context.close()
    await path.fill(savedPath)
    await toggle.click()
    await expect(toggle).toBeEnabled()
    await expect(root).toHaveCSS('background-color', 'rgb(246, 248, 252)')
  }
})

test('Guests can browse every request and run a saved GET in a shared Staging environment', async ({ page, browser }) => {
  await signIn(page)
  const adminRequest = page.request
  const headers = { 'X-CSRFToken': (await page.context().cookies()).find(cookie => cookie.name === 'elryan_csrf')!.value }
  const ticket = `EL-${Date.now()}`
  const name = `Guest catalog ${Date.now()}`
  const collectionResponse = await adminRequest.post('/api/collections/', { headers, data: { name } })
  expect(collectionResponse.ok()).toBeTruthy()
  const { id: collection } = await collectionResponse.json()
  const visitor = await browser.newContext()
  try {
    const created = await adminRequest.post('/api/items/', {
      headers, data: { collection, kind: 'request', name: 'Public product list',
        definition: { path: '/api/products', ticket: `https://tickets.example/browse/${ticket}`, notes: 'Private note' } },
    })
    expect(created.ok()).toBeTruthy()
    const post = await adminRequest.post('/api/items/', {
      headers, data: { collection, kind: 'request', name: 'Create a test product',
        definition: { method: 'POST', path: '/api/products', ticket } },
    })
    expect(post.ok()).toBeTruthy()
    await page.reload()
    await page.getByRole('button', { name: 'My environments', exact: true }).click()
    await page.getByRole('button', { name: 'New environment' }).click()
    await page.getByLabel('Environment name').fill(name)
    await page.getByLabel('Key 1', { exact: true }).fill('host')
    await page.getByLabel('Value 1', { exact: true }).fill('http://mock-api:8050')
    await page.getByLabel('Share with Editors and Guests').check()
    await expect(page.getByRole('dialog').getByRole('combobox')).toHaveCount(0)
    await expect(page.getByText('Use {{variableName}} to reference a variable in a request.', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Save environment' }).click()
    await expect(page.getByRole('button', { name: `Edit ${name}` })).toBeVisible()

    const guest = await visitor.newPage()
    await guest.goto('/')
    const guestTheme = guest.getByRole('banner').getByRole('button', { name: 'Dark mode' })
    await expect(guest.getByRole('heading', { name: 'Welcome back' })).toBeVisible()
    await expect(guestTheme).toHaveAttribute('aria-pressed', 'false')
    await guestTheme.click()
    await expect(guest.locator('html')).toHaveCSS('background-color', 'rgb(11, 16, 32)')
    await guest.reload()
    await expect(guestTheme).toHaveAttribute('aria-pressed', 'true')
    await guest.getByRole('button', { name: 'Enter as a guest' }).click()
    const guestSidebar = guest.getByRole('region', { name: 'Collections' })
    await expect(guest.getByRole('heading', { name: 'API Workspace' })).toBeVisible()
    await expect(guestSidebar.getByRole('button', { name: 'Demo storefront', exact: true })).toBeVisible()
    await expect(guestTheme).toHaveAttribute('aria-pressed', 'true')
    await guest.reload()
    await expect(guestSidebar).toBeVisible()
    await expect(guestTheme).toHaveAttribute('aria-pressed', 'true')
    await expect(guest.getByRole('button', { name: 'New collection', exact: true })).toHaveCount(0)
    const search = guestSidebar.getByPlaceholder('Find endpoint by ticket ID')
    await search.fill(ticket.toLowerCase())
    await expect(guestSidebar.getByText('2 RESULTS')).toBeVisible()
    await guestSidebar.getByRole('button', { name: 'POST Create a test product' }).click()
    await expect(guest.getByRole('heading', { name: 'Create a test product' })).toBeVisible()
    await expect(guest.getByLabel('Request path')).toHaveValue('/api/products')
    await expect(guest.getByRole('button', { name: 'Send request' })).toHaveCount(0)
    await guestSidebar.getByRole('button', { name: 'GET Public product list' }).click()
    await expect(guest.getByLabel('Request path')).not.toBeEditable()
    await guest.getByRole('button', { name: 'Details', exact: true }).click()
    const ticketField = guest.getByLabel('Ticket ID', { exact: true })
    await expect(ticketField).toHaveValue(ticket)
    await expect(ticketField).not.toBeEditable()
    await expect(guest.getByText('Private note')).toHaveCount(0)
    await expect(guest.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0)
    const environment = guest.getByLabel('Request environment')
    await expect(environment.getByRole('option', { name: 'Browser staging', exact: true })).toHaveCount(0)
    await environment.selectOption({ label: name })
    await guest.getByRole('button', { name: 'Send request' }).click()
    await expect(guest.getByText('200 OK', { exact: true })).toBeVisible()
    await guestTheme.click()
    await expect(guest.locator('html')).toHaveCSS('background-color', 'rgb(246, 248, 252)')
    await guest.getByRole('button', { name: 'Exit guest mode' }).click()
    await expect(guest.getByRole('heading', { name: 'Welcome back' })).toBeVisible()
  } finally {
    await visitor.close()
    const { environments } = await (await adminRequest.get('/api/personal-environments/')).json()
    const shared = environments.find((environment: { name: string }) => environment.name === name)
    if (shared) await adminRequest.delete(`/api/personal-environments/${shared.id}/`, { headers })
    await adminRequest.delete(`/api/collections/${collection}/`, { headers, data: { confirm: name } })
  }
})
