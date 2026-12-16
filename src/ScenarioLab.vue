<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { simulate } from './reportTools'

const props = defineProps({ facts: { type: Array, required: true }, scenario: Object })
const base = computed(() => Object.fromEntries(props.facts.map(f => [f.metric, f.current])))
const controls = [
  { key: 'price', label: 'Цена продажи', min: -40, max: 40 },
  { key: 'volume', label: 'Число заказов', min: -50, max: 100 },
  { key: 'cost', label: 'Затраты на заказ', min: -30, max: 30 },
]
const cases = [
  ['Акция −10%', -10, 20, 0],
  ['Поднять цены', 5, -3, 0],
  ['Новый поставщик', 0, 0, -7],
  ['Сбросить', 0, 0, 0],
]
const change = reactive({ price: -10, volume: 20, cost: 0 })
watch(() => props.scenario, scenario => {
  if (scenario) Object.assign(change, scenario)
}, { immediate: true })
const outcome = computed(() => simulate(base.value, change.price, change.volume, change.cost))
const pinned = ref(null)
function pin() {
  pinned.value = { inputs: { ...change }, result: outcome.value }
}
watch(() => props.facts, () => { pinned.value = null })
const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 })
const sign = new Intl.NumberFormat('ru-RU', { signDisplay: 'exceptZero' })
</script>

<template>
  <details v-if="base.orders > 0 && base.gross_profit > 0" class="scenario" :open="!!scenario">
    <summary>Что если изменить цену или объём продаж?</summary>
    <p>Проверь, при каких условиях удастся сохранить валовую прибыль. Расчёт учитывает фильтры и все группы за выбранный период.</p>
    <div class="samples">
      <button v-for="[name, price, volume, cost] in cases" :key="name" type="button"
        @click="Object.assign(change, { price, volume, cost })">{{ name }}</button>
    </div>
    <div class="sliders">
      <label v-for="control in controls" :key="control.key">
        <span>{{ control.label }} <b>{{ sign.format(change[control.key]) }}%</b></span>
        <input v-model.number="change[control.key]" type="range" :min="control.min" :max="control.max"
          :aria-label="control.label" :aria-valuetext="change[control.key] + '%'">
      </label>
    </div>
    <div class="scenario-values" aria-live="polite">
      <div>Выручка<strong>{{ number.format(outcome.revenue) }} ₽</strong></div>
      <div>Валовая прибыль<strong>{{ number.format(outcome.profit) }} ₽</strong></div>
      <div>Разница в прибыли<strong :class="outcome.delta < 0 ? 'negative' : 'positive'">{{ sign.format(outcome.delta) }} ₽</strong></div>
    </div>
    <p>В сценарии <b>{{ number.format(outcome.count) }}</b> заказов.
      <template v-if="outcome.margin !== null"> Валовая маржа <b>{{ number.format(outcome.margin) }}%</b>.</template>
    </p>
    <p v-if="outcome.required === null" class="negative">Цена не покрывает затраты с положительной маржой. Рост заказов не вернёт исходную прибыль.</p>
    <p v-else>Для сохранения прибыли в {{ number.format(base.gross_profit) }} ₽ нужно минимум
      <b>{{ number.format(outcome.required) }}</b> заказов
      ({{ sign.format(outcome.required - base.orders) }} к исходным {{ number.format(base.orders) }}).
      <strong v-if="outcome.required > outcome.count">Не хватает ещё {{ number.format(outcome.required - outcome.count) }}.</strong>
      <strong v-else>Цель достигнута.</strong>
    </p>
    <div class="compare">
      <button type="button" class="outline" @click="pin">{{ pinned ? 'Заменить вариант А' : 'Зафиксировать вариант А' }}</button>
      <button v-if="pinned" type="button" class="text-button" @click="pinned = null">Убрать сравнение</button>
    </div>
    <template v-if="pinned">
      <p>Меняй ползунки для варианта Б. Вариант А останется прежним до смены отчёта.</p>
      <div class="comparison-table">
        <table aria-label="Сравнение сценариев">
          <thead><tr><th>Показатель</th><th>Вариант А</th><th>Вариант Б</th></tr></thead>
          <tbody>
            <tr v-for="control in controls" :key="control.key">
              <th scope="row">{{ control.label }}</th>
              <td>{{ sign.format(pinned.inputs[control.key]) }}%</td><td>{{ sign.format(change[control.key]) }}%</td>
            </tr>
            <tr><th scope="row">Выручка</th><td>{{ number.format(pinned.result.revenue) }} ₽</td><td>{{ number.format(outcome.revenue) }} ₽</td></tr>
            <tr><th scope="row">Валовая прибыль</th><td>{{ number.format(pinned.result.profit) }} ₽</td><td>{{ number.format(outcome.profit) }} ₽</td></tr>
          </tbody>
        </table>
      </div>
      <p role="status"><b :class="outcome.profit < pinned.result.profit ? 'negative' : 'positive'">
        {{ outcome.profit === pinned.result.profit ? 'Валовая прибыль одинакова.' :
          'Вариант ' + (outcome.profit > pinned.result.profit ? 'Б' : 'А') + ' выгоднее на ' + number.format(Math.abs(outcome.profit - pinned.result.profit)) + ' ₽ по валовой прибыли.' }}
      </b></p>
    </template>
    <small v-else>Зафиксируй расчёт и измени условия, чтобы сравнить два варианта.</small>
    <small>Это модель с постоянным составом корзины и тестовой себестоимостью. Изменение спроса задаёшь ты. Сценарий не меняет отчёт и данные в базе.</small>
  </details>
</template>

<style scoped>
.scenario { padding: 14px; margin-top: 16px; border-radius: 10px; background: #eef6f5; font-size: 13px; }
summary { color: #075b48; cursor: pointer; font-weight: 700; font-size: 15px; }
p, small { display: block; margin-top: 9px; }
small { color: var(--muted); font-size: 12px; }
.sliders, .scenario-values { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 12px; margin-top: 15px; }
label span { display: flex; justify-content: space-between; gap: 4px; }
input { accent-color: var(--green); margin: 8px 0 0; width: 100%; }
.scenario-values > div { background: white; border-radius: 7px; padding: 10px; }
.scenario-values strong { display: block; margin-top: 2px; font-size: 16px; font-variant-numeric: tabular-nums; }
.negative { color: #a43828; }
.positive { color: #086c56; }
.compare { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 12px; }
.comparison-table { overflow: auto; }
.comparison-table td { white-space: nowrap; text-align: right; font-variant-numeric: tabular-nums; }
.comparison-table thead th:not(:first-child) { text-align: right; }
</style>
