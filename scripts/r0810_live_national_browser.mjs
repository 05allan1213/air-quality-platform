// Receives ephemeral comparison inputs via stdin. Never write screenshots, traces, or row values.
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

let browser
let profileRoot
let stage = 'configuration'
const require = (condition) => { if (!condition) throw new Error(stage) }
const same = (left, right) => JSON.stringify(left) === JSON.stringify(right)
try {
  const { base, username, password, product, standard, snapshots, hourly, playwright } = JSON.parse(readFileSync(0, 'utf8'))
  require(new URL(base).hostname === '127.0.0.1')
  stage = 'launch'
  // Chrome's SingletonSocket must fit in a Unix-domain socket path.
  profileRoot = mkdtempSync(join(process.env.RUNTIME_DIRECTORY || '/dev/shm', 'a01-browser-'))
  process.env.TMPDIR = profileRoot
  const { chromium } = await import(pathToFileURL(playwright))
  browser = await chromium.launch({ channel: 'chrome', headless: true, env: {
    ...process.env, HOME: profileRoot, XDG_CACHE_HOME: profileRoot, XDG_CONFIG_HOME: profileRoot,
  } })
  const ctx = await browser.newContext({ baseURL: base, serviceWorkers: 'block' })
  const outbound = []
  await ctx.route('**/*', route => {
    if (new URL(route.request().url()).origin === base) return route.continue()
    outbound.push(true)
    return route.abort()
  })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', () => errors.push(true))
  page.setDefaultTimeout(15000)
  stage = 'login'
  const csrf = await ctx.request.get('/api/v1/auth/csrf/')
  require(csrf.ok())
  const login = await ctx.request.post('/api/v1/auth/login/', {
    data: { username, password }, headers: { 'X-CSRFToken': (await csrf.json()).csrf_token },
  })
  require(login.ok())

  const summaries = []
  for (const sample of snapshots) {
    const { at, pins, rows, coverage } = sample
    stage = 'navigate'
    const expectedTime = Date.parse(at)
    const loaded = page.waitForResponse(response => {
      const url = new URL(response.url())
      return url.pathname === '/api/v1/overview/national/' && url.searchParams.has('map_version')
    })
    const url = new URLSearchParams({ standard_series: standard })
    require((await page.goto(`/app?${url}`)).ok())
    const initial = await loaded
    require(initial.ok())
    const snapshot = await initial.json()
    require(!snapshot.synthetic && snapshot.selection.product === product
      && Date.parse(snapshot.snapshot_at) === expectedTime)
    const map = page.getByRole('region', { name: '全国城市地图' })
    const trend = page.getByRole('region', { name: '全国逐时优良占比' })
    const list = page.getByRole('region', { name: '获准显示的城市快照' })
    stage = 'map'
    await map.locator('.map-pin').first().waitFor()
    const mapped = (await map.locator('.map-pin').evaluateAll(nodes => nodes.map(n => Number(n.getAttribute('data-city-id'))))).sort((a, b) => a - b)
    require(same(mapped, [...pins].sort((a, b) => a - b)))
    const text = await map.locator('.map-caption').innerText()
    require(text.includes(`观测 ${coverage.observed} 城 · 已定位 ${coverage.mapped} 城 · 未定位 ${coverage.unlocated} 城 · 截断 ${coverage.truncated} 城`))

    stage = 'hourly'
    await trend.getByRole('img').waitFor()
    await trend.getByText('查看逐时明细').click()
    const hourlyRows = await trend.locator('tbody tr').evaluateAll(nodes => nodes.map(tr => [
      Date.parse(tr.querySelector('time').dateTime),
      ...[...tr.querySelectorAll('td')].map(td => td.textContent.trim()),
    ]))
    const comparable = hourly.filter(p => p.comparable && Date.parse(p.at) <= expectedTime)
    require(hourlyRows.length === 24 && hourlyRows.at(-1)[0] === expectedTime)
    for (const [time, ratio, good, total, expected] of hourlyRows) {
      const point = comparable.find(p => Date.parse(p.at) === time)
      require(expected === '未知')
      if (point) {
        require(Number(good) === point.good && Number(total) === point.comparable
          && Math.abs(parseFloat(ratio) - 100 * point.ratio) <= .05001)
      } else {
        require(ratio === '—' && Number(good) === 0 && Number(total) === 0)
      }
    }

    stage = 'list'
    const more = list.getByRole('button', { name: '加载更多城市' })
    for (let pageNum = 1; pageNum < coverage.pages; ++pageNum) {
      await Promise.all([
        page.waitForResponse(response => {
          const url = new URL(response.url())
          return url.pathname === '/api/v1/overview/national/' && url.searchParams.has('cursor') && response.ok()
        }),
        more.click(),
      ])
      await list.getByText(`已加载 ${Math.min((pageNum + 1) * 100, coverage.observed)} 城`, { exact: true }).waitFor()
    }
    const presented = await list.locator('tbody tr').evaluateAll(nodes => nodes.map(tr => [
      tr.querySelector('th button').textContent.trim(), tr.querySelector('td[data-column=number]').textContent.trim(),
    ]))
    require(presented.length === coverage.observed && presented.length === rows.length && !(await more.count()))
    const normalized = cells => cells.map(([name, value]) => JSON.stringify([name,
      value === null || value === '—' ? null : Number(value.replaceAll(',', ''))])).sort()
    require(same(normalized(presented), normalized(rows)))

    stage = 'map_selection'
    const pin = map.locator('.map-pin[tabindex="0"]')
    const selected = await pin.getAttribute('data-city-id')
    await pin.press('Enter')
    await page.waitForURL(u => u.searchParams.get('focus_city') === selected)
    await map.locator(`.map-pin[data-city-id="${selected}"][aria-pressed="true"]`).waitFor()
    await list.locator('tbody tr[aria-current="true"]').waitFor()
    summaries.push({ at, city_rows: presented.length, pins: mapped.length, hourly_grid: hourlyRows.length,
      comparable_hours: comparable.length, map_selection: true })
  }
  stage = 'same_origin'
  require(outbound.length === 0 && errors.length === 0)
  process.stdout.write(JSON.stringify({ stage: 'verified', session_ok: true, same_origin: true, snapshots: summaries }))
} catch {
  process.stdout.write(JSON.stringify({ stage }))
  process.exitCode = 1
} finally {
  try { await browser?.close() }
  finally { if (profileRoot) rmSync(profileRoot, { recursive: true, force: true }) }
}
