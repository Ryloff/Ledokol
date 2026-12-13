<script setup>
import { computed, ref, watch } from 'vue'
import ReportChart from './ReportChart.vue'
const emit = defineEmits(['explore'])

const props = defineProps({
  report: { type: Object, required: true },
})

const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 })
const tableOverride = ref(null)
function drill(index) {
  const target = props.report.chart?.targets?.[index]
  if (!target) return
  const next = { month: 'day', week: 'day', day: 'category', category: 'region', region: 'category', manager: 'category' }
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
const timeLabels = { Месяц: 'Данные по месяцам', Неделя: 'Данные по неделям', Дата: 'Данные по дням' }
const partialLabel = computed(() => ({ Месяц: 'Неполный месяц', Неделя: 'Неполная неделя' })[props.report.chart?.dimension])
const hasPartial = computed(() => rows.value.some((row) => row.partial))
const tableVisible = computed(() => tableOverride.value ?? timeline.value)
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
  <p v-if="!indicator || report.analysis" class="report-summary">{{ report.text }}</p>

  <div v-if="indicator" class="metric-result">
    <p v-if="indicator.label && !timeline" class="metric-result-label">
      {{ indicator.label }}
    </p>
    <output class="metric-result-value" :aria-label="report.metric">
      <span>{{ number.format(indicator.value) }}</span>
      <span class="metric-result-unit">{{ report.unit }}</span>
    </output>
    <p class="metric-result-period">{{ report.explain.period }}</p>
    <p v-if="indicator.partial" class="metric-result-period">{{ partialLabel }}</p>
  </div>

  <template v-else-if="multiple">
    <ReportChart :chart="report.chart" :unit="report.unit" @drill="drill" />
    <p v-if="report.chart.targets?.some(Boolean)" class="report-period-note">
      Нажми на столбец, точку или строку таблицы, чтобы открыть подробности.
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
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </template>
</template>
