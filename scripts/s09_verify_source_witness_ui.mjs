// S09 exact-run ordinary authenticated SPA verification; private expectations on stdin.
import { createRequire } from 'node:module'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
const require = createRequire(`${process.cwd()}/package.json`)
const { chromium, expect } = require('@playwright/test')
const base = 'http://127.0.0.1:8099'
const nationalPath = '/api/v1/overview/national/'
const loginPath = '/api/v1/auth/login/'
const indicators = ['AQI', 'PM2.5', 'PM10', 'SO2', 'NO2', 'CO', 'O3']
const labels = { 'PM2.5': 'PM₂.₅', PM10: 'PM₁₀', NO2: 'NO₂', SO2: 'SO₂', CO: 'CO', O3: 'O₃' }
const {account, endpoint, facts} = JSON.parse(await readFile('/dev/stdin','utf8'))
const {run, rows} = facts
const at = run.observed_at, atMs = Date.parse(at), product = String(run.product)
const end = new Date(atMs + 3600000).toISOString()
const result = {status:'FAIL', phase:'browser_start', browser_clock:new Date().toISOString(), read_requests:0, local_session_posts:0}
const invariant = (ok, code) => { if (!ok) {const error = new Error(code); error.probe = true; throw error} }
const canonicalStamp = stamp => {
  const match = /^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,6}))?(?:Z|\+00:00)$/.exec(stamp)
  return match && `${match[1]}.${(match[2] ?? '').padEnd(6,'0')}Z`
}
const stampEqual = (a,b) => !!canonicalStamp(a) && canonicalStamp(a)===canonicalStamp(b)
const display = value => value == null ? '—' : value.replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1')
const unit = value => value?.replace('μ','µ') ?? ''
const valid = r => r.quality==='valid' && r.value!==null
const fixes = r => [r.indicator,r.window_definition,r.standard_series]
const sameSeries = (a,b) => fixes(a).every((x,i) => x===fixes(b)[i])
let browser, ctx, page
let forbidden=0, pinnedNational=0, uiErrors=0

function match(r,f) {
  invariant(r && f,'missing_reading')
  invariant(r.revision===f.revision && r.revision_no===1 && r.key===f.key && r.product===f.product, 'logical_key_and_revision')
  invariant(r.source==='cnemc' && r.synthetic===false && r.quality===f.quality, 'source_and_quality')
  invariant(endpoint==='A07' ? r.site_epoch===f.entity : r.city===f.city, 'object_identity')
  invariant(sameSeries(r,f) && r.unit===f.unit && r.report_kind===f.report_kind, 'series_identity')
  invariant(stampEqual(r.observed_at,f.at) && stampEqual(r.fetched_at,f.fetched_at) && r.source_local_date===f.source_local_date, 'observation_and_acquisition_time')
  invariant(r.attribution===f.credit && r.fetched_at_basis==='contributing_batch','first_batch_attribution')
  invariant(['source_timezone','timezone_basis','standard_basis','source_time','issue'].every(k=>(r[k]??null)===(f[k]??null)), 'source_label_zone_standard_and_quality_reason')
  invariant(r.value===f.value && r.censor_limit===f.censor_limit && r.censor_direction===f.censor_direction,'value_or_censor_disagreement')
}
function matchSet(real,wanted) {
  invariant(real.length===wanted.length && new Set(real.map(r=>r.revision)).size===real.length,'reading_count')
  const expected=new Map(wanted.map(r=>[r.revision,r]))
  for(const row of real) match(row,expected.get(row.revision))
}
function url(path,q) { return path+(q ? '?'+new URLSearchParams(q).toString() : '') }
async function get(path,q) {
  invariant(/^\/api\/v1\//.test(path),'get_path')
  const res=await ctx.request.get(url(path,q),{maxRedirects:0,timeout:8500})
  result.read_requests++
  invariant(res.ok(),`http_${res.status()}`)
  return res.json()
}
function watch(path, condition=()=>true) {
  return page.waitForResponse(r=>{
    const u=new URL(r.url());return u.origin===base && u.pathname===path && r.request().method()==='GET' && condition(u.searchParams)
  },{timeout:12500}).then(async r=>{invariant(r.ok(),`ui_http_${r.status()}`);return r.json()})
}
async function uiRoot(path) {
  const res=await page.goto(path,{waitUntil:'domcontentloaded',timeout:12000})
  invariant(res?.ok() && new URL(page.url()).origin===base,'ui_document')
  const bytes=await res.body()
  result.spa_document_sha256=createHash('sha256').update(bytes).digest('hex')
}
async function allQuality(which,target) {
  const read=await get('/api/v1/observations/query/',{
    product, source:'cnemc', [which]:String(target), mode:'window', report_kind:'hourly',
    window_definition:rows[0].window_definition, indicators:indicators.join(','), quality:'all', start:at, end, page_size:'100',
  })
  invariant(read.synthetic===false && read?.page?.next_cursor===null && read.selection?.quality==='all' &&
      String(read.selection.product)===product && stampEqual(read.selection.start,at) && stampEqual(read.selection.end,end) &&
      read.selection?.[which]?.length===1 && String(read.selection[which][0])===String(target),'all_quality_selection')
  matchSet(read.results,rows)
  return read.results.length
}
async function national() {
  result.phase='national_api'
  const validRows=rows.filter(valid)
  const beijing=rows.find(r=>r.city_code==='110000')
  const byCity=new Map(validRows.map(r=>[r.city,r]))
  const filter={product,at,standard_series:'HJ633-2026',home:'1',page_size:'100',map_version:'points-v1',map_limit:'400'}
  const seen=new Set(), pins=new Set(), cursors=new Set()
  let cursor, mapVersion, coverage, pages=0
  do {
    invariant(++pages<=4,'city_page_limit')
    const body=await get(nationalPath,cursor?{...filter,cursor}:filter)
    invariant(body.synthetic===false && String(body.selection?.product)===product && stampEqual(body.snapshot_at,at),'fixed_national_snapshot')
    invariant(body.state==='ok' && body.map?.coverage,'national_state')
    const thisCoverage=body.map.coverage
    invariant(thisCoverage.observed===validRows.length && thisCoverage.mapped===body.map.items.length && thisCoverage.truncated===0 &&
              thisCoverage.mapped+thisCoverage.unlocated===thisCoverage.observed,'national_coverage')
    invariant(mapVersion===undefined || body.map.snapshot_version===mapVersion,'national_snapshot_changed')
    const found=new Set()
    for (const x of body.map.items) {
      invariant(!found.has(x.city) && x.series?.length===1,'duplicate_map_city')
      const f=byCity.get(x.city)
      const point=x.series[0]
      invariant(f && point.revision===f.revision && point.standard_series===f.standard_series &&
         point.value===f.value && point.attribution===f.credit,'map_reduced_reading')
      invariant(x.place_id===f.place && (!f.place_from || Date.parse(f.place_from)<=atMs) && Number.isFinite(x.latitude) && Number.isFinite(x.longitude),'map_attributable_location')
      found.add(x.city)
    }
    if(pages===1) { for(const id of found)pins.add(id); coverage=thisCoverage; mapVersion=body.map.snapshot_version }
    else invariant(pins.size===found.size && [...pins].every(x=>found.has(x)),'national_map_changed')
    for (const x of body.results) {
      invariant(!seen.has(x.city) && x.series?.length===1 && x.name===byCity.get(x.city)?.city_name,'duplicate_or_unknown_national_city')
      match(x.series[0],byCity.get(x.city)); seen.add(x.city)
    }
    cursor=body.page.next_cursor
    invariant(!cursor || !cursors.has(cursor),'national_loop_cursor')
    if(cursor)cursors.add(cursor)
  }while(cursor)
  invariant(seen.size===validRows.length && validRows.every(f=>seen.has(f.city)),'national_list_vs_full_sql')
  result.phase='national_ui'
  const first=watch(nationalPath,q=>!q.has('focus_city'))
  await uiRoot('/app?standard_series=HJ633-2026')
  const firstBody=await first
  invariant(stampEqual(firstBody.snapshot_at,at) && String(firstBody.selection?.product)===product,'ui_unpinned_snapshot')
  let cityPath='map_pin'
  if(pins.has(beijing.city)) {
    const pin=page.locator(`.map-pin[data-city-id="${beijing.city}"]`)
    await expect(pin).toBeVisible()
    const name=await pin.getAttribute('aria-label')
    invariant(name.includes(`AQI ${beijing.value} ·`),'dom_beijing_aqi')
    const focus=watch(nationalPath,q=>q.get('focus_city')===String(beijing.city))
    await pin.press('Enter')
    const focused=await focus
    invariant(stampEqual(focused.snapshot_at,at) && focused.focused?.city===beijing.city,'ui_focused_scope')
    matchSet(focused.focused.series,[beijing])
    await expect(pin).toHaveAttribute('aria-pressed','true')
    invariant((await pin.getAttribute('aria-label')).includes(beijing.city_name),'dom_beijing_focused_identity')
  } else {
    await expect(page.locator(`.map-pin[data-city-id="${beijing.city}"]`)).toHaveCount(0)
    if (valid(beijing)) {
      const focus=watch(nationalPath,q=>q.get('focus_city')===String(beijing.city))
      await uiRoot(`/app?standard_series=HJ633-2026&focus_city=${beijing.city}`)
      const focused=await focus
      invariant(stampEqual(focused.snapshot_at,at) && focused.focused?.city===beijing.city,'ui_unmapped_focus_scope')
      matchSet(focused.focused.series,[beijing])
      const tr=page.getByRole('row').filter({hasText:beijing.city_name})
      await expect(tr.locator('td[data-column="number"]').first()).toHaveText(display(beijing.value))
      cityPath='unlocated_list'
    } else cityPath='no_valid_beijing_pin'
  }
  invariant(pinnedNational>=1,'national_request_not_pinned')
  return {source_objects:rows.length,list_rows:seen.size,pages,map:coverage,beijing_surface:cityPath,national_ui_transport_pinned:pinnedNational}
}
async function city() {
  const target=rows[0]
  result.phase='city_all_quality_api'
  const exactCount=await allQuality('cities',target.city)
  result.phase='city_ui'
  const cpath=`/api/v1/cities/${target.city}/`
  const displayed=watch(cpath,q=>q.get('product')===product&&stampEqual(q.get('at'),at))
  const aq=rows.find(r=>r.indicator==='AQI')
  await uiRoot(url(`/app/cities/${target.city}`,{product,at,window:target.window_definition,standard_series:aq.standard_series}))
  const snapshot=await displayed
  const validRows=rows.filter(valid)
  invariant(snapshot.product===target.product && snapshot.synthetic===false && snapshot.city===target.city && stampEqual(snapshot.snapshot_at,at),'city_fixed_snapshot')
  invariant(snapshot.slots.length===7 && new Set(snapshot.slots.map(s=>s.indicator)).size===7,'city_slot_count')
  for(const f of rows) {
    const slot=snapshot.slots.find(s=>s.indicator===f.indicator)
    invariant(slot?.state===(valid(f)?'ok':'unavailable'),'city_slot_qualification')
  }
  matchSet(snapshot.slots.flatMap(s=>s.results),validRows)
  await expect(page.getByRole('heading',{name:target.city_name,exact:true})).toBeVisible()
  if(validRows.length) {
    const siteTime=page.locator('.city-snapshot-time time')
    await expect(siteTime).toBeVisible()
    invariant(stampEqual(await siteTime.getAttribute('datetime'),at),'city_dom_time')
  } else await expect(page.locator('.city-snapshot-time')).toContainText('当前条件下无城市观测')
  await expect(page.locator('.city-hero-aqi strong')).toHaveText(valid(aq)?display(aq.value):'—')
  const region=page.getByRole('region',{name:'六项污染物浓度',exact:true})
  for(const f of rows.filter(r=>r.indicator!=='AQI')) {
    const card=region.locator('article').filter({has:page.getByRole('heading',{name:labels[f.indicator],exact:true})})
    await expect(card.locator('.city-metric-reading strong')).toHaveText(valid(f)?display(f.value):'—')
    if(valid(f)) await expect(card.locator('.city-metric-reading small')).toHaveText(unit(f.unit))
    else await expect(card.locator('.city-metric-reading small')).toHaveCount(0)
  }
  return {exact_all_quality:exactCount,page_snapshot_valid:validRows.length,ui_aqi:valid(aq)?'valid':'unavailable',ui_concentration_cards:6,ui_same_window_concentrations:validRows.filter(r=>r.indicator!=='AQI').length}
}
async function station() {
  const target=rows[0]
  result.phase='station_all_quality_api'
  const exactCount=await allQuality('site_epochs',target.entity)
  result.phase='station_ui'
  const spath=`/api/v1/stations/${target.station}/`
  const shown=watch(spath,q=>q.get('product')===product&&q.get('site_epoch')===String(target.entity)&&stampEqual(q.get('as_of'),at))
  await uiRoot(url(`/app/stations/${target.station}`,{product,site_epoch:target.entity,as_of:at}))
  const detail=await shown
  invariant(detail.product===target.product && detail.synthetic===false && detail.station===target.station &&
    detail.identity?.site_epoch===target.entity && stampEqual(detail.as_of,at),'station_fixed_scope')
  invariant(detail.results.every(r=>r.quality==='valid' && Date.parse(r.observed_at)<=atMs),'station_latest_valid_bound')
  const targetWindow=detail.results.filter(r=>stampEqual(r.observed_at,at))
  matchSet(targetWindow,rows.filter(valid))
  await expect(page.getByRole('heading',{name:detail.identity.station_name || target.station_name,exact:true})).toBeVisible()
  const recent=page.getByRole('region',{name:'最近观测记录',exact:true})
  let rendered=0, carry=0, inWindow=0
  for(const [indicator,label] of Object.entries(labels)) {
    const expected=rows.find(f=>f.indicator===indicator && valid(f))
    const slot=detail.results.filter(r=>r.indicator===indicator).sort((a,b)=>Date.parse(b.observed_at)-Date.parse(a.observed_at))[0]
    const card=page.locator('article.station-metric').filter({has:page.getByRole('heading',{name:label,exact:true})})
    const cell=recent.locator('tbody tr').filter({has:page.getByRole('rowheader',{name:label,exact:true})})
    if(!slot) {
      invariant(!expected,'same_hour_valid_pollutant_missing')
      await expect(card.locator('.kpi-reading')).toHaveText('—')
      await expect(cell).toHaveCount(0)
      continue
    }
    invariant(slot.source==='cnemc' && slot.product===target.product && slot.site_epoch===target.entity,'station_ui_slot_scope')
    if(expected) {match(slot,expected); inWindow++}
    else {invariant(Date.parse(slot.observed_at)<atMs,'missing_slot_falsely_new'); carry++}
    await expect(cell.locator('.station-record-value')).toHaveText(display(slot.value))
    await expect(cell.locator('.station-record-unit')).toHaveText(unit(slot.unit))
    await expect(cell.locator('.station-record-source')).toHaveText(slot.attribution)
    invariant(stampEqual(await cell.locator('time').getAttribute('datetime'),slot.observed_at),'station_ui_record_time')
    await expect.poll(()=>card.locator('.kpi-reading').evaluate(el=>[...el.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim())).toBe(display(slot.value))
    invariant(stampEqual(await card.locator('time').getAttribute('datetime'),slot.observed_at),'station_card_time')
    rendered++
  }
  await expect(recent.locator('tbody tr')).toHaveCount(rendered)
  if(!rendered)await expect(recent.getByRole('status')).toContainText('没有可显示的观测记录')
  return {exact_all_quality:exactCount,source_hour_valid:targetWindow.length,ui_concentration_cards:6,ui_same_window_concentrations:inWindow,
    ui_older_labeled_concentrations:carry,ui_visible_concentrations:rendered}
}

try {
  browser=await chromium.launch({channel:'chrome',timeout:8500})
  ctx=await browser.newContext({baseURL:base,viewport:{width:1440,height:900},timezoneId:'Asia/Shanghai',serviceWorkers:'block'})
  result.phase='ordinary_session_login'
  const csrf=await get('/api/v1/auth/csrf/')
  const session=await ctx.request.post(loginPath,{data:account,headers:{'X-CSRFToken':csrf.csrf_token},maxRedirects:0,timeout:8000})
  result.local_session_posts++
  invariant(session.ok(),'ordinary_login')
  const capability=await get('/api/v1/me/capabilities/')
  invariant(JSON.stringify(capability.workspaces)==='["user"]' && capability.actions?.length===0,'not_an_ordinary_account')
  // There is no `at` URL input in M01. Only forward this UI GET with pinned at/product.
  // Both the app and underlying Django responses remain real; no route.fulfill/mock.
  await ctx.route('**/*',async route=>{
    const req=route.request(), u=new URL(req.url())
    if(u.origin!==base || !['GET','HEAD'].includes(req.method())){forbidden++;return route.abort()}
    if(endpoint==='A01' && req.method()==='GET' && u.pathname===nationalPath) {
      if(u.searchParams.has('at') && !stampEqual(u.searchParams.get('at'),at)) {forbidden++;return route.abort()}
      u.searchParams.set('product',product);u.searchParams.set('at',at);pinnedNational++
      return route.continue({url:u.href})
    }
    return route.continue()
  })
  await ctx.routeWebSocket('**/*', socket => { forbidden++; return socket.close() })
  page=await ctx.newPage()
  page.setDefaultTimeout(7500)
  page.on('pageerror',()=>uiErrors++)
  result.checks=await ({A01:national,A03:city,A07:station}[endpoint])()
  invariant(!forbidden && !uiErrors,'browser_origin_methods_or_pageerror')
  result.status='PASS'; result.phase='complete'
  result.qualities=Object.fromEntries([...new Set(rows.map(r=>r.quality))].sort().map(q=>[q,rows.filter(r=>r.quality===q).length]))
  result.true_zeros=rows.filter(r=>valid(r)&&display(r.value)==='0').length
} catch(e) { result.failure=e?.probe ? e.message : (e?.name==='TimeoutError'?'browser_timeout':'browser_assertion') }
finally {
  if (browser) await browser.close()
  result.forbidden_requests=forbidden;result.page_errors=uiErrors
  console.log(JSON.stringify(result))
  process.exitCode = result.status==='PASS'?0:1
}
