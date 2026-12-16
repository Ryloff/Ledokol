// Only consume a complete scenario phrase. Questions with dates, filters or
// other assumptions must go through the normal question router.
export function scenarioFromText(question) {
  const text = question.toLowerCase().replaceAll('ё', 'е').trim().replace(/[?!.]+$/, '')
  const match = text.match(/^что,?\s+если\s+(?:(?:дать|сделать|ввести)\s+)?(скидк[ау]|снизить цен[ыу]|поднять цен[ыу]|повысить цен[ыу])\s+(?:на\s+)?(\d{1,2})\s*%(?:,?\s+(?:а |и )?(?:увеличить (?:число |количество )?заказ(?:ы|ов)|заказ(?:ы|ов) (вырастут|станет больше|упадут|станет меньше)) на (\d{1,3})\s*%)?$/u)
  if (!match) return null
  const price = Number(match[2]) * (/^(скид|сниз)/.test(match[1]) ? -1 : 1)
  const volume = Number(match[4] ?? 0) * (['упадут', 'станет меньше'].includes(match[3]) ? -1 : 1)
  if (Math.abs(price) > 40 || volume < -50 || volume > 100) return null
  return { price, volume, cost: 0 }
}

// Prices and per-order cost move independently. Order count is always integral.
export function simulate({ revenue, cost, orders }, pricePct, volumePct, costPct) {
  const count = Math.round(orders * (100 + volumePct) / 100)
  const sales = revenue * (100 + pricePct)
  const expenses = cost * (100 + costPct)
  const baseline = revenue - cost
  const projectedRevenue = Math.round(sales * count / (100 * orders))
  const projectedCost = Math.round(expenses * count / (100 * orders))
  const profit = projectedRevenue - projectedCost
  const required = sales > expenses ? Math.ceil(baseline * 100 * orders / (sales - expenses)) : null
  return {
    count, revenue: projectedRevenue, profit, delta: profit - baseline,
    margin: projectedRevenue ? profit / projectedRevenue * 100 : null,
    required,
  }
}

function cell(value) {
  if (typeof value === 'number') return String(value).replace('.', ',')
  let text = String(value ?? '')
  if (/^\s*[=+@-]/.test(text)) text = "'" + text
  return '"' + text.replaceAll('"', '""') + '"'
}

export function reportCsv({ chart, metric, unit, value, explain, analysis, columns = [] }) {
  const rows = [[chart?.dimension ?? 'Период', metric + ', ' + unit, 'Период отчёта', 'Фильтры', 'Полнота периода']]
  if (chart) {
    chart.labels.forEach((label, index) => {
      const period = analysis && chart.dimension === 'Период' && index === 0
        ? analysis.previous_period : explain.period
      rows.push([label, chart.values[index], period, explain.filters, chart.partial?.[index] ? 'Неполный' : ''])
    })
  } else {
    rows.push([explain.period, value, explain.period, explain.filters, explain.coverage])
  }
  rows.forEach((row, i) => row.splice(2, 0, ...columns.map(col => i ? col.values[i - 1] : col.metric + ', ' + col.unit)))
  return '\uFEFF' + rows.map(row => row.map(cell).join(';')).join('\r\n')
}

export function downloadReport(report) {
  const url = URL.createObjectURL(new Blob([reportCsv(report)], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = [report.metric, report.plan?.start, report.plan?.end].filter(Boolean).join(' ') + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function matchesQuery(text, query) {
  const clean = s => String(s).toLowerCase().replaceAll('ё', 'е')
  const source = clean(text)
  return clean(query).trim().split(/\s+/).every(word => source.includes(word))
}

// Keep the original index for drill-down, secondary measures and partial flags.
export function tableRows(rows, columns, query, sortKey, direction) {
  const visible = rows.filter(row => matchesQuery(row.label, query))
  if (sortKey === null) return visible
  const get = row => sortKey === -1 ? row.label : sortKey === 0 ? row.value : columns[sortKey - 1].values[row.index]
  return visible.sort((a, b) => {
    const x = get(a), y = get(b)
    if (x == null || y == null) return Number(x == null) - Number(y == null)
    return direction * (sortKey === -1 ? String(x).localeCompare(String(y), 'ru', { numeric: true }) : x - y)
  })
}
