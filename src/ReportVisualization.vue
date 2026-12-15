<script setup>
import { computed, ref, watch } from 'vue'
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
    label, value: chart.values[index], partial: chart.partial?.[index] ?? false,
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

watch(() => props.report, () => { tableOverride.value = null })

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
      <span>{{ number.format(indicator.value) }}</span>
      <span class="metric-result-unit">{{ report.unit }}</span>
    </output>
    <p v-for="col in report.columns" :key="col.metric">{{ col.metric }} · {{ col.values[0] == null ? '—' : number.format(col.values[0]) + ' ' + col.unit }}</p>
    <p class="metric-result-period">{{ report.explain.period }}</p>
    <button v-if="report.chart?.targets?.[0] && indicator.label && !timeline" class="text-button" type="button" @click="drill(0)">Открыть подробности →</button>
    <p v-if="indicator.partial" class="metric-result-period">{{ partialLabel }}</p>
  </div>

  <template v-else-if="multiple">
    <ReportChart v-if="timeline || rows.length <= 12" :chart="report.chart" :unit="report.unit" @drill="drill" />
    <p v-if="report.chart.targets?.some(Boolean)" class="report-period-note">
      {{ !timeline && rows.length > 12 ? 'Выбери строку для детализации.' : 'Нажми на график или строку таблицы, чтобы открыть подробности.' }}
    </p>
    <p v-if="hasPartial" class="report-period-note">
      Крайние периоды могут быть неполными. В таблице отмечены строки, где учтены только даты внутри запроса и доступных данных.
    </p>
    <div class="report-table-block">
      <button type="button" class="text-button" :aria-expanded="tableVisible"
        @click="toggleTable">{{ tableVisible ? 'Свернуть таблицу' : 'Показать таблицу' }}</button>
      <div v-if="tableVisible" class="report-table" role="region"
        :aria-label="timeLabels[report.chart.dimension] ?? 'Данные отчёта'" :tabindex="rows.length > 8 ? 0 : undefined">
        <table>
          <thead>
            <tr>
              <th scope="col">{{ report.chart.dimension }}</th>
              <th scope="col">{{ report.metric }}, {{ report.unit }}</th>
              <th v-for="col in report.columns" :key="col.metric" scope="col">{{ col.metric }}, {{ col.unit }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in rows" :key="index">
              <th scope="row">
                <button v-if="report.chart.targets?.[index]" class="text-button" type="button" @click="drill(index)">{{ row.label }} ↗</button>
                <template v-else>{{ row.label }}</template>
                <small v-if="row.partial" class="partial-period">{{ partialLabel }}</small>
              </th>
              <td>{{ number.format(row.value) }}</td>
              <td v-for="col in report.columns" :key="col.metric">{{ col.values[index] == null ? '—' : number.format(col.values[index]) }}</td>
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
</style>
