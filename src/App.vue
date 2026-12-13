<script setup>
import { computed, defineAsyncComponent, onMounted, ref } from 'vue'
import ReportVisualization from './ReportVisualization.vue'

const ChatAnswer = defineAsyncComponent(() => import('./ChatAnswer.vue'))
const samples = [
  { question: 'Выручка по регионам за 4 квартал', mode: 'report' },
  { question: 'Выручка по месяцам за ноябрь 2026', mode: 'report' },
  { question: 'Сколько заказов по месяцам за год', mode: 'report' },
  { question: 'Выручка по неделям за последние 4 недели', mode: 'report' },
  { question: 'Валовая маржа по категориям за ноябрь', mode: 'report' },
  { question: 'Продажи за ноябрь', mode: 'report' },
  { question: 'Как увеличить продажи?', mode: 'report' },
  { question: 'Объясни средний чек на примере', mode: 'chat' },
  { question: 'Придумай идеи для промо магазина', mode: 'chat' },
]
const amount = new Intl.NumberFormat('ru-RU')
const signed = new Intl.NumberFormat('ru-RU', { signDisplay: 'exceptZero', maximumFractionDigits: 2 })
const section = ref('analysis')
const mode = ref('auto')
const input = ref('')
const catalog = ref([])
const history = ref([])
const reports = ref([])
const selected = ref(null)
const busy = ref(false)
const saving = ref(false)
const loadingReports = ref(false)
const status = ref(null)
const error = ref('')

const result = computed(() => selected.value?.answer)
const periods = computed(() => result.value?.explain)
const analysis = computed(() => result.value?.analysis)

function formatted(value, unit, withSign = false) {
  if (value === null) return '—'
  return `${(withSign ? signed : amount).format(value)} ${unit}`
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
  const response = await fetch('/api/' + path, options)
  const data = await response.json()
  if (!response.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : 'Проверь параметры запроса.')
  }
  return data
}

async function ask(question, metricId = null, contextQuestion = null, preferLocal = false, requestMode = mode.value) {
  if (!question.trim() || busy.value) return
  section.value = 'analysis'
  busy.value = true
  error.value = ''
  input.value = ''
  try {
    const body = {
      question: question.trim(), metric_id: metricId, context_question: contextQuestion, prefer_local: preferLocal,
      mode: requestMode,
      chat_history: requestMode === 'report' ? [] : selected.value?.chatContext ?? [],
    }
    const answer = await api('ask', body)
    const entry = {
      question: answer.question ?? body.question,
      metricId: answer.metric_id ?? metricId,
      answer,
      chatContext: answer.type === 'chat' ? body.chat_history : [],
    }
    if (answer.type === 'chat' && answer.parser === 'gigachat') {
      entry.chatContext = [...body.chat_history, { question: entry.question, answer: answer.text.slice(0, 6000) }].slice(-4)
    }
    selected.value = entry
    history.value.unshift(entry)
  } catch (problem) {
    input.value = question
    error.value = problem.message
  } finally {
    busy.value = false
  }
}

function submit() {
  const context = mode.value !== 'chat' && result.value?.reason === 'metric' ? selected.value.question : null
  return ask(input.value, null, context)
}

function askSample(sample) {
  mode.value = 'auto'
  return ask(sample.question, null, null, false, sample.mode)
}

function view(entry) {
  selected.value = entry
  error.value = ''
  section.value = 'analysis'
}

async function showReports() {
  section.value = 'reports'
  error.value = ''
  if (loadingReports.value) return
  loadingReports.value = true
  try {
    reports.value = await api('reports')
  } catch (problem) {
    if (section.value === 'reports') error.value = problem.message
  } finally {
    loadingReports.value = false
  }
}

async function save() {
  const entry = selected.value
  if (!entry || saving.value || entry.id) return
  saving.value = true
  error.value = ''
  try {
    const saved = await api('reports', {
      question: entry.question,
      metric_id: entry.metricId,
      plan: entry.answer.plan,
      parser: entry.answer.parser,
      assumed_period: entry.answer.explain.assumed_period,
      advice: entry.answer.analysis?.advice,
      advice_source: entry.answer.analysis?.source,
    })
    entry.id = saved.id
    if (selected.value === entry) selected.value = { ...entry }
  } catch (problem) {
    error.value = problem.message
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  const demo = ask(samples[0].question, null, null, true, 'report')
  const [availability, metrics] = await Promise.allSettled([api('health'), api('catalog')])
  if (availability.status === 'fulfilled') status.value = availability.value
  if (metrics.status === 'fulfilled') catalog.value = metrics.value
  await demo
})
</script>

<template>
  <div class="workspace">
    <aside class="sidebar">
      <a class="brand" href="/" aria-label="BI без аналитика, главная">
        <span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>
        <span>BI без аналитика</span>
      </a>
      <nav aria-label="Разделы">
        <button type="button" :class="{ active: section === 'analysis' }" @click="section = 'analysis'; error = ''">Анализ продаж</button>
        <button type="button" :class="{ active: section === 'reports' }" @click="showReports">Сохранённые отчёты</button>
      </nav>
      <div v-if="history.length" class="history">
        <h2>Последние запросы</h2>
        <button v-for="(entry, index) in history.slice(0, 6)" :key="index" type="button" @click="view(entry)">
          {{ entry.question }}
        </button>
      </div>
      <p class="sidebar-footer"><span aria-hidden="true"></span>{{ status ? 'PostgreSQL подключён' : 'Локальная база' }}</p>
    </aside>

    <main>
      <header class="page-header">
        <div>
          <h1>{{ section === 'analysis' ? 'Анализ продаж' : 'Сохранённые отчёты' }}</h1>
          <p v-if="section === 'analysis'">Получи отчёт по данным или задай обычный вопрос GigaChat.</p>
        </div>
        <span class="mode">Демо · тестовые данные</span>
      </header>

      <p v-if="error" class="error" role="alert">{{ error }}</p>

      <template v-if="section === 'analysis'">
        <section class="card composer" aria-label="Вопрос ассистенту">
          <form @submit.prevent="submit">
            <div class="composer-controls">
              <label for="question">Вопрос ассистенту</label>
              <label class="mode-picker">
                Режим
                <select v-model="mode" :disabled="busy">
                  <option value="auto">Авто</option>
                  <option value="report">Отчёт</option>
                  <option value="chat">Чат</option>
                </select>
              </label>
            </div>
            <div class="input-row">
              <input id="question" v-model="input" type="text" maxlength="500" placeholder="Спроси про продажи или предложи тему для разговора">
              <button type="submit" class="primary" :disabled="busy || !input.trim()">Спросить <span aria-hidden="true">→</span></button>
            </div>
          </form>
          <div class="samples" aria-label="Примеры вопросов">
            <button type="button" v-for="sample in samples" :key="sample.question" :disabled="busy" @click="askSample(sample)">{{ sample.question }}</button>
          </div>
        </section>

        <p v-if="busy" class="loading" role="status">Готовлю ответ…</p>
        <p v-else-if="result?.parser_notice" class="parser-notice" role="status">
          {{ result.parser_notice }} Запрос разобран локально.
        </p>

        <section v-if="result?.type === 'clarify' && !busy" class="card clarification">
          <p class="question">{{ selected.question }}</p>
          <h2>{{ result.text }}</h2>
          <p v-if="result.parser === 'gigachat'" class="question">Уточнение от GigaChat</p>
          <div v-if="result.options.length" class="samples">
            <button v-for="option in result.options" :key="option.metric_id" type="button"
              @click="ask(selected.question, option.metric_id, null, false, 'report')">{{ option.label }}</button>
          </div>
        </section>

        <section v-if="result?.type === 'chat' && !busy" class="card ordinary-chat">
          <details v-if="selected.chatContext.length > 1 && result.parser === 'gigachat'" class="previous-chat">
            <summary>Предыдущие сообщения</summary>
            <div v-for="(turn, index) in selected.chatContext.slice(0, -1)" :key="index">
              <p class="question">{{ turn.question }}</p>
              <ChatAnswer :text="turn.answer" />
            </div>
          </details>
          <p class="question">{{ selected.question }}</p>
          <h2>{{ result.parser === 'gigachat' ? 'Ответ GigaChat' : 'Чат' }}</h2>
          <ChatAnswer :text="result.text" />
        </section>

        <div v-if="result?.type === 'answer' && !busy" class="result-grid">
          <section class="card report">
            <div class="report-header">
              <div>
                <p class="question">{{ selected.question }}</p>
                <h2>{{ result.metric }}</h2>
              </div>
              <button type="button" class="outline" :disabled="saving || !!selected.id" @click="save">
                {{ selected.id ? 'Сохранён' : saving ? 'Сохраняю…' : 'Сохранить' }}
              </button>
            </div>
            <ReportVisualization :report="result" />
          </section>
          <section class="card calculation">
            <h2>Как посчитано</h2>
            <dl>
              <dt>Формула</dt><dd>{{ periods.formula }}</dd>
              <dt>Период</dt>
              <dd>
                {{ periods.period }}
                <small v-if="periods.assumed_period">Выбран по умолчанию</small>
                <small v-if="periods.coverage">{{ periods.coverage }}</small>
              </dd>
              <dt>Фильтры</dt><dd>{{ periods.filters }}</dd>
              <dt>Источник</dt><dd>{{ periods.source }}</dd>
              <dt>Данные по</dt><dd>{{ periods.freshness }}</dd>
              <template v-if="result.parser">
                <dt>Разбор вопроса</dt><dd>{{ result.parser === 'gigachat' ? 'GigaChat' : 'Локальные правила' }}</dd>
              </template>
            </dl>
            <details>
              <summary>SQL и параметры</summary>
              <pre>{{ result.sql }}</pre>
              <pre>{{ JSON.stringify(result.parameters) }}</pre>
            </details>
          </section>
        </div>

        <section v-if="analysis && !busy" class="card analysis" aria-label="Развёрнутый анализ">
          <h2>Развёрнутый анализ</h2>
          <div class="analysis-periods">
            <p><strong>Отчётный период</strong> {{ analysis.current_period }}</p>
            <p><strong>Базовый период</strong> {{ analysis.previous_period }}</p>
          </div>
          <p v-if="analysis.unavailable" role="status">{{ analysis.unavailable }}</p>
          <div class="analysis-table" tabindex="0" aria-label="Показатели двух периодов">
            <table>
              <thead><tr><th>Показатель</th><th>Базовый</th><th>Отчётный</th><th>Изменение</th></tr></thead>
              <tbody>
                <tr v-for="fact in analysis.facts" :key="fact.metric">
                  <th scope="row">{{ fact.label }}</th>
                  <td>{{ formatted(fact.previous, fact.unit) }}</td>
                  <td>{{ formatted(fact.current, fact.unit) }}</td>
                  <td>
                    {{ formatted(fact.delta, fact.unit === '%' ? 'п. п.' : fact.unit, true) }}
                    <small v-if="fact.unit !== '%' && fact.percent !== null">({{ signed.format(fact.percent) }}%)</small>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <template v-if="analysis.comparable">
            <h3>Вклад в изменение выручки</h3>
            <p class="analysis-caveat">{{ analysis.summary }}</p>
            <ul class="factor-list">
              <li v-for="factor in analysis.factors" :key="factor.label">
                {{ factor.label }} <strong>{{ formatted(factor.value, '₽', true) }}</strong>
              </li>
            </ul>
            <div v-if="analysis.groups.length" class="impact-grid">
              <div v-for="group in analysis.groups" :key="group.dimension">
                <h4>{{ group.dimension }}</h4>
                <ul>
                  <li v-for="item in group.values" :key="item.label">
                    <span>{{ item.label }}</span> <strong>{{ formatted(item.delta, '₽', true) }}</strong>
                  </li>
                </ul>
              </div>
            </div>
            <p v-if="analysis.notice" class="parser-notice">{{ analysis.notice }} Показаны локальные рекомендации.</p>
            <div v-if="analysis.advice" class="advice">
              <h3>{{ analysis.source === 'gigachat' ? 'Рекомендации GigaChat' : 'Рекомендации' }}</h3>
              <p class="analysis-caveat">В базе есть заказы. Для проверки причин нужны данные о трафике, остатках, рекламе или скидках.</p>
              <div class="advice-grid">
                <div>
                  <h4>Гипотезы для проверки</h4>
                  <ul><li v-for="hypothesis in analysis.advice.hypotheses" :key="hypothesis">{{ hypothesis }}</li></ul>
                </div>
                <div>
                  <h4>Что сделать</h4>
                  <ol><li v-for="action in analysis.advice.actions" :key="action">{{ action }}</li></ol>
                </div>
              </div>
              <div v-if="analysis.advice.experiments?.length" class="experiments">
                <h4>Примеры экспериментов</h4>
                <ol><li v-for="experiment in analysis.advice.experiments" :key="experiment">{{ experiment }}</li></ol>
              </div>
            </div>
          </template>
        </section>

        <section v-if="catalog.length" class="metrics" aria-label="Каталог метрик">
          <h2>Каталог метрик</h2>
          <div class="metric-grid">
            <button v-for="metric in catalog" :key="metric.id" type="button" :disabled="busy" @click="ask(metric.example, null, null, false, 'report')">
              <strong>{{ metric.name }}</strong>
              <span>{{ metric.formula }}</span>
            </button>
          </div>
        </section>
      </template>

      <section v-else class="card saved">
        <p v-if="loadingReports" role="status">Загружаю отчёты…</p>
        <p v-else-if="!reports.length && !error">Сохранённые отчёты появятся здесь.</p>
        <button v-for="report in reports" :key="report.id" type="button" @click="view(report)">
          <strong>{{ report.question }}</strong>
          <span>{{ report.answer.explain.period }}</span>
        </button>
      </section>
    </main>
  </div>
</template>
