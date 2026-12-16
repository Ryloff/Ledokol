<script setup>
import { computed, ref, watch } from 'vue'
import { tableRows } from './reportTools'
import ReportChart from './ReportChart.vue'
const emit = defineEmits(['explore'])

const props = defineProps({
  report: { type: Object, required: true },
})

const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 })
const tableOverride = ref(null)
const leader = computed(() => props.report.chart?.leader)
function drill(index) {
  const target = props.report.chart?.targets?.[index]
  if (!target) return
  const next = { hour: 'quarter_hour', quarter_hour: 'minute', minute: 'category', quarter: 'month', month: 'day', week: 'day', day: 'category', category: 'region', region: 'category', manager: 'category' }
  emit('explore', { ...target, dimension: next[props.report.plan.dimension], limit: 0 })
}

const rows = computed(() => {
  const chart = props.report.chart
  return chart ? chart.labels.map((label, index) => ({
    index, label, value: chart.values[index], partial: chart.partial?.[index] ?? false,
  })) : []
})
const multiple = computed(() => rows.value.length > 1)
const timeline = computed(() => props.report.chart?.kind === 'line')
const timeLabels = { Квартал: 'Данные по кварталам', Месяц: 'Данные по месяцам', Неделя: 'Данные по неделям', Дата: 'Данные по дням' }
const partialLabel = computed(() => ({ Квартал: 'Неполный квартал', Месяц: 'Неполный месяц', Неделя: 'Неполная неделя' })[props.report.chart?.dimension] ?? 'Часть интервала')
const hasPartial = computed(() => rows.value.some((row) => row.partial))
const tableVisible = computed(() => tableOverride.value ?? Boolean(timeline.value || leader.value || props.report.columns?.length || rows.value.length > 12))
const indicator = computed(() => {
  if (rows.value.length === 1) return rows.value[0]
  if (Number.isFinite(props.report.value) && !multiple.value) return { value: props.report.value }
  return null
})

const search = ref('')
const sortKey = ref(null)
const direction = ref(1)
const measure = ref(0)
const metrics = computed(() => [props.report, ...(props.report.columns ?? [])])
const graph = computed(() => measure.value ? { ...props.report.chart, values: metrics.value[measure.value].values } : props.report.chart)
const visibleRows = computed(() => tableRows(rows.value, props.report.columns, search.value, sortKey.value, direction.value))
const headings = computed(() => [props.report.chart.dimension, ...metrics.value.map(m => m.metric + ', ' + m.unit)])
function resetTable() {
  search.value = ''
  sortKey.value = null
}
function sortBy(key) {
  direction.value = sortKey.value === key ? -direction.value : key === -1 ? 1 : -1
  sortKey.value = key
}
watch(() => props.report, () => {
  tableOverride.value = null
  measure.value = 0
  resetTable()
})

function toggleTable() {
  tableOverride.value = !tableVisible.value
}
</script>

<template>
  <section v-if="leader" class="metric-result leader">
    <strong>{{ report.text }}</strong>
    <p v-if="report.metric_id === 'gross_profit'">Выручка {{ number.format(leader.revenue) }} ₽ минус себестоимость {{ number.format(leader.cost) }} ₽.</p>
    <p v-if="leader.gap === 0">Следующее место с таким же результатом.</p>
    <p v-else-if="leader.gap != null">Разрыв со вторым местом — {{ number.format(leader.gap) }} {{ report.unit === '%' ? 'п. п.' : report.unit }}</p>
    <button v-if="report.chart.targets?.[0]" type="button" class="text-button" @click="drill(0)">
      {{ ['week', 'month'].includes(report.plan.dimension) ? 'Разобрать по дням' : 'Открыть подробности' }} →
    </button>
  </section>
  <p v-else-if="!indicator || report.analysis" class="report-summary">{{ report.text }}</p>

  <div v-if="indicator && !leader" class="metric-result">
    <p v-if="indicator.label && !timeline" class="metric-result-label">
      {{ indicator.label }}
    </p>
    <output class="metric-result-value" :aria-label="report.metric">
      <span>{{ indicator.value == null ? '—' : number.format(indicator.value) }}</span>
      <span class="metric-result-unit">{{ report.unit }}</span>
    </output>
    <p v-for="col in report.columns" :key="col.metric">{{ col.metric }} · {{ col.values[0] == null ? '—' : number.format(col.values[0]) + ' ' + col.unit }}</p>
    <p class="metric-result-period">{{ report.explain.period }}</p>
    <button v-if="report.chart?.targets?.[0] && indicator.label && !timeline" class="text-button" type="button" @click="drill(0)">Открыть подробности →</button>
    <p v-if="indicator.partial" class="metric-result-period">{{ partialLabel }}</p>
  </div>

  <template v-else-if="multiple">
    <template v-if="timeline || rows.length <= 12">
      <div v-if="metrics.length > 1" class="samples" role="group" aria-label="Показатель графика">
        <button v-for="(metric, i) in metrics" :key="i" type="button" :aria-pressed="measure === i"
          @click="measure = i">{{ metric.metric }}, {{ metric.unit }}</button>
      </div>
      <ReportChart :chart="graph" :unit="metrics[measure].unit" @drill="drill" />
    </template>
    <p v-if="report.chart.targets?.some(Boolean)" class="report-period-note">
      {{ !timeline && rows.length > 12 ? 'Выбери строку для детализации.' : 'Нажми на график или строку таблицы, чтобы открыть подробности.' }}
    </p>
    <p v-if="hasPartial" class="report-period-note">
      Крайние периоды могут быть неполными. В таблице отмечены строки, где учтены только даты внутри запроса и доступных данных.
    </p>
    <div class="report-table-block">
      <button type="button" class="text-button" :aria-expanded="tableVisible"
        @click="toggleTable">{{ tableVisible ? 'Свернуть таблицу' : 'Показать таблицу' }}</button>
      <div v-if="tableVisible" class="table-tools">
        <input v-model="search" class="lookup" type="search" placeholder="Поиск по названию или дате" aria-label="Поиск по названию или дате">
        <span role="status">{{ visibleRows.length }} из {{ rows.length }}</span>
        <button v-if="search || sortKey !== null" type="button" class="text-button" @click="resetTable">Сбросить</button>
      </div>
      <p v-if="tableVisible && (search || sortKey !== null)" class="report-period-note">Поиск и порядок строк действуют только в таблице. В CSV попадёт весь отчёт.</p>
      <div v-if="tableVisible" class="report-table" role="region"
        :aria-label="timeLabels[report.chart.dimension] ?? 'Данные отчёта'" :tabindex="rows.length > 8 ? 0 : undefined">
        <table>
          <thead>
            <tr>
              <th v-for="(title, i) in headings" :key="i" scope="col"
                :aria-sort="sortKey !== i - 1 ? 'none' : direction > 0 ? 'ascending' : 'descending'">
                <button type="button" class="sort" @click="sortBy(i - 1)">{{ title }}
                  <span aria-hidden="true">{{ sortKey !== i - 1 ? '↕' : direction > 0 ? '↑' : '↓' }}</span>
                </button>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!visibleRows.length"><td :colspan="headings.length">Ничего не найдено</td></tr>
            <tr v-for="row in visibleRows" :key="row.index">
              <th scope="row">
                <button v-if="report.chart.targets?.[row.index]" class="text-button" type="button" @click="drill(row.index)">{{ row.label }} ↗</button>
                <template v-else>{{ row.label }}</template>
                <small v-if="row.partial" class="partial-period">{{ partialLabel }}</small>
              </th>
              <td>{{ row.value == null ? '—' : number.format(row.value) }}</td>
              <td v-for="col in report.columns" :key="col.metric">{{ col.values[row.index] == null ? '—' : number.format(col.values[row.index]) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </template>
</template>

<style scoped>
.leader { min-height: 0; font-size: 14px; }
.leader strong { font-size: 19px; color: var(--green); }
.leader button { justify-self: start; }
.report-table td, .report-table thead th:not(:first-child) { text-align: right; }
.sort { background: transparent; padding: 4px 0; border: 0; color: var(--green); text-align: inherit; }
.table-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin: 8px 0; font-size: 13px; color: var(--muted); }
.lookup { flex: 1 1 190px; }
.samples button[aria-pressed=true] { background: var(--green); color: white; }
</style>
