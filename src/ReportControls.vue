<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ report: { type: Object, required: true } })
const emit = defineEmits(['explore'])
const plan = props.report.plan
const start = ref(plan.start)
const end = ref(plan.end)
const dimensions = [
  ['', 'Итог'], ...(plan.from_time ? [['minute', 'Минуты'], ['quarter_hour', '15 мин']] : []),
  ['hour', 'Часы'], ['day', 'Дни'], ['week', 'Недели'], ['month', 'Месяцы'], ['quarter', 'Кварталы'],
  ['region', 'Регионы'], ['category', 'Категории'], ['manager', 'Менеджеры'],
]
const money = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 })
const signed = new Intl.NumberFormat('ru-RU', { signDisplay: 'exceptZero', maximumFractionDigits: 2 })
const cards = computed(() => {
  const keys = ['revenue', 'orders', 'avg_check', 'gross_profit']
  if (!keys.includes(plan.metric_id) && props.report.overview.facts.some(f => f.metric === plan.metric_id)) keys[3] = plan.metric_id
  return keys.map(key => props.report.overview.facts.find(fact => fact.metric === key))
})
const filterKeys = ['regions', 'categories', 'managers']
</script>

<template>
  <div v-if="report.overview && !report.columns?.length" class="overview">
    <button v-for="fact in cards" :key="fact.metric" type="button" :aria-pressed="fact.metric === plan.metric_id"
      @click="emit('explore', { metric_id: fact.metric })">
      <span>{{ fact.label }}</span>
      <b>{{ money.format(fact.current) }} {{ fact.unit }}</b>
      <span v-if="fact.delta !== null" :class="{ up: fact.delta > 0, down: fact.delta < 0 }">
        {{ fact.unit === '%' ? signed.format(fact.delta) + ' п. п.' : fact.percent === null ? '—' : signed.format(fact.percent) + '%' }}
      </span>
    </button>
  </div>
  <p v-if="report.overview && !report.columns?.length" class="comparison">
    {{ plan.limit ? 'Все группы до отбора топа' : 'Итоги' }} за {{ report.explain.period }}
    <template v-if="report.overview.comparable"> · сравнение с {{ report.overview.previous_period }}</template>
  </p>
  <div class="dimensions" role="group" aria-label="Разбивка отчёта">
    <button v-for="[key, text] in dimensions" :key="key" type="button"
      :aria-pressed="plan.dimension === key" @click="emit('explore', { dimension: key, limit: 0 })">{{ text }}</button>
  </div>
  <div class="adjust">
    <details>
      <summary>{{ plan.from_time ? 'Выбрать целые дни' : 'Изменить даты' }}</summary>
      <form @submit.prevent="emit('explore', { start, end })">
        <label>С <input v-model="start" type="date" min="1900-01-01" :max="end || '2100-12-31'" required></label>
        <label>По <input v-model="end" type="date" :min="start || '1900-01-01'" max="2100-12-31" required></label>
        <button type="submit" class="outline">Применить</button>
      </form>
    </details>
    <template v-for="key in filterKeys" :key="key">
      <button v-if="plan[key].length" type="button" class="remove" :aria-label="'Снять фильтр ' + plan[key].join(', ')"
        @click="emit('explore', { [key]: [] })">{{ plan[key].join(', ') }} ×</button>
    </template>
    <button v-if="plan.limit" type="button" class="remove" @click="emit('explore', { limit: 0 })">{{ plan.rank === 'asc' ? 'Минимум' : 'Топ' }}-{{ plan.limit }} ×</button>
    <button v-if="plan.days || plan.min_amount || plan.max_amount" type="button" class="remove"
      @click="emit('explore', { days: '', min_amount: 0, max_amount: 0 })">Снять условия ×</button>
  </div>
</template>

<style scoped>
.overview { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 130px), 1fr)); gap: 6px; margin-top: 12px; }
.overview button { display: grid; align-content: start; gap: 3px; border-radius: 9px; border: 1px solid var(--border); padding: 10px; text-align: left; color: var(--muted); font-size: 12px; background: #fff; }
.overview b { color: var(--ink); font-size: clamp(14px, 1.3vw, 18px); font-variant-numeric: tabular-nums; letter-spacing: -.03em; overflow-wrap: anywhere; }
.overview button[aria-pressed=true], .overview button:hover { border-color: #53a38b; background: #eff9f5; }
.up { color: #067056; }
.down { color: #a43828; }
.comparison { font-size: 12px; color: var(--muted); margin: 7px 0; }
.dimensions, .adjust, form { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; font-size: 12px; margin-top: 10px; }
.dimensions button, .remove { border: 0; border-radius: 5px; background: #f0f4f3; color: #25443d; padding: 6px 9px; }
.dimensions button:hover, .remove:hover { background: #dcedea; }
.dimensions button[aria-pressed=true] { color: white; background: var(--green); }
.adjust { margin-bottom: 12px; }
.adjust details[open] { width: 100%; }
summary { color: var(--green); cursor: pointer; margin-right: 7px; }
input { font: inherit; border: 1px solid #b9d1c9; border-radius: 6px; padding: 6px; }
</style>
