// SQL expectations, Session credentials and browser data stay in memory.
// See the input schema below. Output contains phases and counts only.
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const hour = 3_600_000
const indicators = ['AQI', 'PM2.5', 'PM10', 'SO2', 'NO2', 'CO', 'O3']
const labels = new Map(indicators.map((indicator, i) => [indicator, ['AQI', 'PM₂.₅', 'PM₁₀', 'SO₂', 'NO₂', 'CO', 'O₃'][i]]))
const qualities = { valid: '有效', suspect: '可疑', missing: '缺测', invalid: '无效', censored: '删失', disputed: '有争议' }
const hourly = 'hourly_label_unspecified'
const historyPath = '/api/v1/observations/query/'
let stage = 'configuration'
let browser
let profileRoot
function require(condition) { if (!condition) throw new Error(stage) }
const same = (left, right) => JSON.stringify(left) === JSON.stringify(right)
const sameRows = (left, right) => same(left.map(row => JSON.stringify(row)).sort(), right.map(row => JSON.stringify(row)).sort())
const decimal = value => value == null ? null : String(value).replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1')
const unit = value => value === '1' ? '' : value.replace('μ', 'µ')
const at = row => Date.parse(row.observed_at ?? row.at)
const series = row => [row.indicator, row.window_definition, row.standard_series, row.unit]
const rowTuple = row => [at(row), ...series(row), row.quality, decimal(row.value),
  decimal(row.censor_limit), row.censor_direction || '']
function reading(row) {
  if (row?.quality === 'valid' || row?.quality === 'suspect') return decimal(row.value) ?? '—'
  if (row?.quality === 'censored' && row.censor_limit != null) {
    if (['lt', 'below', '<'].includes(row.censor_direction)) return `<${decimal(row.censor_limit)}`
    if (['gt', 'above', '>'].includes(row.censor_direction)) return `>${decimal(row.censor_limit)}`
  }
  return '—'
}
const valid = row => row.quality === 'valid' && row.value != null
const sortedByDate = rows => [...rows].sort((a, b) => at(a) - at(b))
const sameId = (left, right) => left != null && right != null && String(left) === String(right)
const siteTuple = (row, name) => [String(row.station), String(row.site_epoch), name]
const apiSite = row => siteTuple(row, row.station_name ?? row.site_name)
function matches(path, query = {}) {
  return response => {
    const url = new URL(response.url())
    return url.pathname === path && Object.entries(query).every(([key, value]) => url.searchParams.get(key) === String(value))
  }
}
async function read(response) {
  require(response?.ok())
  return response.json()
}
function projection(data, product, source) {
  require(data.synthetic === false && sameId(data.product, product) && data.source === source)
}
function observations(rows, expected, product, source, object, id) {
  require(rows.every(row => row.synthetic === false && sameId(row.product, product) && row.source === source && sameId(row[object], id)))
  require(sameRows(rows.map(rowTuple), expected.map(rowTuple)))
}
async function trendRows(dialog) {
  return dialog.locator('tbody tr').evaluateAll(nodes => nodes.map(tr => [
    Date.parse(tr.querySelector('time').dateTime),
    ...[...tr.querySelectorAll('td')].slice(1).map(cell => cell.textContent.trim()),
  ]))
}

try {
  // Rows: {indicator, at, value, unit, quality, standard_series, window_definition,
  //         censor_direction?, censor_limit?} from SQL, inclusive of both sampled hours.
  // Directory: {station, site_epoch, name} for each active S epoch at the chosen hour.
  const { base, username, password, playwright, city, station } = JSON.parse(readFileSync(0, 'utf8'))
  require(new URL(base).hostname === '127.0.0.1' && new URL(base).origin === base)
  const cityTime = Date.parse(city.at), stationTime = Date.parse(station.at)
  const aqi = sortedByDate(city.rows.filter(row => row.indicator === 'AQI' && row.standard_series === city.standard && row.window_definition === hourly))
  require(aqi.length >= 2 && at(aqi.at(-1)) === cityTime && aqi.every(row => reading(row) !== '—'))
  const stationKey = station.check
  const site = station.directory.find(row => sameId(row.station, stationKey.station) && sameId(row.site_epoch, stationKey.site_epoch))
  const pm = sortedByDate(stationKey.rows.filter(row => row.indicator === 'PM2.5' && row.window_definition === hourly && valid(row)))
  require(site && pm.length >= 2 && at(pm.at(-1)) === stationTime)

  stage = 'launch'
  profileRoot = mkdtempSync(join(process.env.RUNTIME_DIRECTORY || '/dev/shm', 'cs-'))
  const { chromium } = await import(pathToFileURL(playwright))
  const previousTmp = process.env.TMPDIR
  process.env.TMPDIR = profileRoot
  try {
    browser = await chromium.launch({ channel: 'chrome', headless: true, env: {
      ...process.env, HOME: profileRoot, XDG_CACHE_HOME: profileRoot, XDG_CONFIG_HOME: profileRoot,
    } })
  } finally {
    if (previousTmp === undefined) delete process.env.TMPDIR
    else process.env.TMPDIR = previousTmp
  }
  const context = await browser.newContext({ baseURL: base, serviceWorkers: 'block' })
  let outbound = 0
  let pageErrors = 0
  await context.route('**/*', route => {
    if (new URL(route.request().url()).origin === base) return route.continue()
    outbound++
    return route.abort()
  })
  const page = await context.newPage()
  page.on('pageerror', () => pageErrors++)
  page.setDefaultTimeout(15000)
  const watch = (path, query) => page.waitForResponse(matches(path, query)).catch(() => undefined)

  stage = 'login'
  const csrf = await read(await context.request.get('/api/v1/auth/csrf/', { maxRedirects: 0 }))
  const session = await context.request.post('/api/v1/auth/login/', {
    data: { username, password }, headers: { 'X-CSRFToken': csrf.csrf_token }, maxRedirects: 0,
  })
  require(session.ok())

  stage = 'city_snapshot_api'
  const cityPath = `/api/v1/cities/${city.id}/`
  const directoryPath = `${cityPath}stations/`
  const snapshotPending = watch(cityPath, { product: city.product })
  let directoryPending = watch(directoryPath, { product: station.product })
  const cityHistoryPending = watch(historyPath, { product: city.product, cities: city.id, indicators: 'AQI' })
  const initial = new URLSearchParams({ product: city.product, at: city.at, standard_series: city.standard,
    station_product: station.product, station_at: station.at, window: hourly })
  const [navigation, cityResponse] = await Promise.all([page.goto(`/app/cities/${city.id}?${initial}`), snapshotPending])
  require(navigation.ok())
  const snapshot = await read(cityResponse)
  projection(snapshot, city.product, city.source)
  require(snapshot.state === 'ok' && sameId(snapshot.city, city.id) && snapshot.city_name === city.name &&
    Date.parse(snapshot.snapshot_at) === cityTime && snapshot.standard_series === city.standard &&
    sameRows(snapshot.slots.map(slot => slot.indicator), indicators))
  const cityLatest = city.rows.filter(row => at(row) === cityTime && valid(row))
  require(snapshot.slots.every(slot => slot.state === (cityLatest.some(row => row.indicator === slot.indicator) ? 'ok' : 'unavailable')))
  observations(snapshot.slots.flatMap(slot => slot.results), cityLatest, city.product, city.source, 'city', city.id)

  stage = 'city_snapshot_page'
  await page.getByRole('heading', { level: 1, name: city.name, exact: true }).waitFor()
  const cityHero = page.getByRole('region', { name: /当前空气质量/ })
  const cityMetrics = page.getByRole('region', { name: '六项污染物浓度' })
  require((await cityHero.locator('.city-hero-aqi strong').innerText()).trim() === reading(aqi.at(-1)))
  for (const indicator of indicators.slice(1)) {
    const metric = cityMetrics.locator('.city-metric').filter({ has: page.getByRole('heading', { name: labels.get(indicator), exact: true }) })
    const expected = cityLatest.find(row => row.indicator === indicator && row.window_definition === hourly)
    require((await metric.locator('.city-metric-reading strong').innerText()).trim() === reading(expected))
    if (!expected) require((await metric.locator('.city-data-status').innerText()).trim() === '未披露')
    const displayedUnit = metric.locator('.city-metric-reading small')
    require((await displayedUnit.count() ? (await displayedUnit.innerText()).trim() : '') ===
      (expected && reading(expected) !== '—' ? unit(expected.unit) : ''))
  }

  stage = 'city_history_api'
  const cityHistory = await read(await cityHistoryPending)
  require(cityHistory.synthetic === false && sameId(cityHistory.selection.product, city.product) && !cityHistory.page.next_cursor)
  observations(cityHistory.results, aqi, city.product, city.source, 'city', city.id)

  stage = 'city_history_page'
  const cityTrend = page.getByRole('region', { name: '已存 C 小时观测' })
  await cityTrend.getByRole('img', { name: /已存 C 小时观测 AQI/ }).locator('canvas, svg').first().waitFor()
  await cityTrend.getByRole('button', { name: '查看数据报表' }).click()
  const cityDialog = page.getByRole('dialog', { name: '已存 C 小时观测数据表' })
  await cityDialog.locator('tbody tr').last().waitFor()
  const cityTable = await trendRows(cityDialog)
  const citySlots = Array.from({ length: 24 }, (_, i) => {
    const time = cityTime - (23 - i) * hour
    const row = aqi.find(item => at(item) === time)
    return [time, reading(row), row ? qualities[row.quality] : '缺测']
  })
  require(same(cityTable, citySlots))
  await page.keyboard.press('Escape')
  await cityDialog.waitFor({ state: 'hidden' })

  stage = 'station_directory'
  const directory = page.getByRole('region', { name: '城市监测站点' })
  const next = directory.getByRole('button', { name: '站点下一页' })
  const directoryRows = []
  let stationLink
  const pageCap = station.directory.length
  for (let i = 0; i < pageCap; i++) {
    const data = await read(await directoryPending)
    projection(data, station.product, station.source)
    require(sameId(data.city, city.id) && Date.parse(data.at) === stationTime && data.results.length > 0 &&
      data.results.every(row => sameId(row.city, city.id)))
    const rows = directory.locator('tbody tr')
    const first = data.results[0]
    const firstLink = directory.getByRole('link', { name: `查看详情，${first.station_name ?? first.site_name}，站点 ${first.station}`, exact: true })
    await firstLink.waitFor()
    const presented = await rows.evaluateAll(nodes => nodes.map(tr => {
      const target = new URL(tr.querySelector('a').href)
      return [target.pathname.split('/').at(-1), target.searchParams.get('site_epoch'), tr.querySelector('th').textContent.trim()]
    }))
    require(same(presented, data.results.map(apiSite)))
    directoryRows.push(...presented)
    const hasTarget = data.results.some(row => sameId(row.station, site.station) && sameId(row.site_epoch, site.site_epoch))
    if (hasTarget) stationLink = directory.getByRole('link', { name: `查看详情，${site.name}，站点 ${site.station}`, exact: true })
    if (!data.page.next_cursor) break
    directoryPending = watch(directoryPath, { cursor: data.page.next_cursor, product: station.product })
    await next.click()
  }
  require(sameRows(directoryRows, station.directory.map(row => siteTuple(row, row.name))) && stationLink)
  // Return to the representative row if the full directory traversed past its page.
  const previous = directory.getByRole('button', { name: '站点上一页' })
  for (let i = 0; i < pageCap && await stationLink.count() === 0; i++) {
    const pageReady = watch(directoryPath, { product: station.product })
    await previous.click()
    const data = await read(await pageReady)
    const first = data.results[0]
    await directory.getByRole('link', { name: `查看详情，${first.station_name ?? first.site_name}，站点 ${first.station}`, exact: true }).waitFor()
  }

  stage = 'station_latest_api'
  const stationPath = `/api/v1/stations/${site.station}/`
  const latestPending = watch(stationPath, { product: station.product, site_epoch: site.site_epoch })
  const stationHistoryPending = watch(historyPath, { product: station.product, site_epochs: site.site_epoch, indicators: 'PM2.5' })
  await stationLink.click()
  const detail = await read(await latestPending)
  projection(detail, station.product, station.source)
  require(detail.state === 'ok' && sameId(detail.station, site.station) && sameId(detail.site_epoch, site.site_epoch) &&
    sameId(detail.identity.city, city.id) && same(apiSite(detail.identity), siteTuple(site, site.name)) && Date.parse(detail.as_of) === stationTime)
  const lastBySeries = new Map(sortedByDate(stationKey.rows.filter(row => at(row) <= stationTime && valid(row))).map(row => [JSON.stringify(series(row)), row]))
  const stationLatest = [...lastBySeries.values()]
  observations(detail.results, stationLatest, station.product, station.source, 'site_epoch', site.site_epoch)

  stage = 'station_latest_page'
  await page.getByRole('heading', { level: 2, name: site.name, exact: true }).waitFor()
  const recent = page.getByRole('region', { name: '最近观测记录' })
  await recent.locator('tbody tr').first().waitFor()
  const currentRows = await recent.locator('tbody tr').evaluateAll(nodes => nodes.map(tr => [
    Date.parse(tr.querySelector('time').dateTime), tr.querySelector('th').textContent.trim(),
    tr.querySelector('.station-record-value').textContent.trim(), tr.querySelector('.station-record-unit').textContent.trim(),
  ]))
  const described = stationLatest.sort((a, b) => at(b) - at(a) || a.window_definition.localeCompare(b.window_definition))
  const visible = indicators.slice(1).flatMap(indicator => {
    const available = described.filter(row => row.indicator === indicator)
    const chosen = available.find(row => row.quality === 'valid') ?? available[0]
    return chosen ? [[at(chosen), labels.get(indicator), reading(chosen), reading(chosen) === '—' ? '—' : unit(chosen.unit)]] : []
  })
  require(sameRows(currentRows, visible))

  stage = 'station_history_api'
  const stationHistory = await read(await stationHistoryPending)
  require(stationHistory.synthetic === false && sameId(stationHistory.selection.product, station.product) && !stationHistory.page.next_cursor)
  observations(stationHistory.results, pm, station.product, station.source, 'site_epoch', site.site_epoch)

  stage = 'station_history_page'
  const stationTrend = page.getByRole('region', { name: '历史趋势', exact: true })
  await stationTrend.getByRole('img', { name: /PM₂.₅ 历史趋势/ }).locator('canvas, svg').first().waitFor()
  await stationTrend.getByRole('button', { name: '趋势数据表' }).click()
  const stationDialog = page.getByRole('dialog', { name: 'PM₂.₅ 趋势数据表' })
  await stationDialog.locator('tbody tr').last().waitFor()
  const stationTable = await trendRows(stationDialog)
  const stationSlots = pm.flatMap((row, i) => [
    ...(i > 0 && at(row) - at(pm[i - 1]) > hour ? [[at(pm[i - 1]) + hour, '—', '序列间断']] : []),
    [at(row), reading(row), qualities[row.quality]],
  ])
  require(same(stationTable, stationSlots))

  stage = 'same_origin'
  require(outbound === 0 && pageErrors === 0)
  process.stdout.write(JSON.stringify({ stage: 'verified', session_ok: true, same_origin: true,
    city_snapshot_rows: cityLatest.length, city_unavailable_slots: snapshot.slots.filter(slot => slot.state === 'unavailable').length, city_history_hours: aqi.length, city_table_slots: cityTable.length,
    station_directory_rows: directoryRows.length, station_detail_rows: stationLatest.length,
    station_page_rows: currentRows.length, station_history_hours: pm.length, station_table_slots: stationTable.length }))
} catch {
  process.stdout.write(JSON.stringify({ stage }))
  process.exitCode = 1
} finally {
  try { await browser?.close() }
  finally { if (profileRoot) rmSync(profileRoot, { recursive: true, force: true }) }
}
