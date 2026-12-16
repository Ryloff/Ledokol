import { test } from 'node:test'
import assert from 'node:assert/strict'
import { reportCsv, scenarioFromText, simulate } from '../src/reportTools.js'

test('only unambiguous supported scenarios activate the calculator', () => {
  assert.deepEqual(scenarioFromText('Что если дать скидку 10%, а заказы вырастут на 20%?'), {price: -10, volume: 20, cost: 0})
  assert.deepEqual(scenarioFromText('Что, если поднять цену на 5% и заказы упадут на 3%?'), {price: 5, volume: -3, cost: 0})
  assert.deepEqual(scenarioFromText('Что если дать скидку 10%?'), {price: -10, volume: 0, cost: 0})
  assert.equal(scenarioFromText('Что если дать скидку 10% в Москве?'), null)
  assert.equal(scenarioFromText('Что если дать скидку 90%?'), null)
})

const base = { revenue: 10000, cost: 7000, orders: 100 }

test('CSV includes every requested measure alongside its group', () => {
  const csv = reportCsv({
    chart: { dimension: 'Регион', labels: ['Казань'], values: [1800] },
    metric: 'Выручка', unit: '₽', columns: [{ metric: 'Средний чек', unit: '₽', values: [900] }],
    explain: { period: 'Ноябрь', filters: '' },
  })
  assert.ok(csv.includes('"Средний чек, ₽"'))
  assert.ok(csv.includes('"Казань";1800;900;'))
})

test('reset preserves the baseline', () => {
  assert.deepEqual(simulate(base, 0, 0, 0), {
    count: 100, revenue: 10000, profit: 3000, delta: 0, margin: 30, required: 100,
  })
})

test('sales growth may conceal a gross profit loss', () => {
  const promo = simulate(base, -10, 20, 0)
  assert.equal(promo.revenue, 10800)
  assert.equal(promo.delta, -600)
  assert.equal(promo.required, 150)
  assert.equal(simulate(base, -10, 50, 0).delta, 0)
})

test('round the required number of orders up, handle zero and negative margin', () => {
  assert.equal(simulate(base, 0, 0, -10).required, 82)
  assert.equal(simulate(base, -30, 0, 0).required, null)
  assert.equal(simulate(base, -40, 0, 0).required, null)
})

test('CSV preserves decimals, partial periods and quoted text without spreadsheet formulas', () => {
  const csv = reportCsv({
    chart: { dimension: 'Неделя', labels: ['=1+2'], values: [27.87], partial: [true] },
    metric: 'Маржа', unit: '%', explain: { period: 'Ноябрь', filters: 'А;"Б"' },
  })
  assert.ok(csv.startsWith('\uFEFF'))
  assert.ok(csv.includes('"\u0027=1+2";27,87;"Ноябрь";"А;""Б""";"Неполный"'))
})

import { matchesQuery, tableRows } from '../src/reportTools.js'

test('search accepts unordered Russian words and ё', () => {
  assert.ok(matchesQuery('Отчёт по Москве', ' мос   отчет '))
  assert.ok(!matchesQuery('Москва', 'Москва декабрь'))
})
const rows = ['Город 10', 'Город 2', 'Казань'].map((label, index) => ({ index, label, value: [20, 0, 10][index] }))
const keys = (...args) => tableRows(rows, [{ values: [null, 8, 2] }], ...args).map(row => row.index)
test('sorting and filtering keep drill indices and preserve source order', () => {
  assert.deepEqual(keys('город', -1, 1), [1, 0])
  assert.deepEqual(keys('', 0, -1), [0, 2, 1])
  assert.deepEqual(keys('нет', 0, 1), [])
  assert.deepEqual(keys('', null, 1), [0, 1, 2])
})
test('unavailable secondary values stay last in both directions', () => {
  assert.deepEqual(keys('', 1, 1), [2, 1, 0])
  assert.deepEqual(keys('', 1, -1), [1, 2, 0])
})
