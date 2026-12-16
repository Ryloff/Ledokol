<script setup>
import { computed, defineAsyncComponent, nextTick, onMounted, ref } from 'vue'
import ReportVisualization from './ReportVisualization.vue'
import ReportControls from './ReportControls.vue'
import ScenarioLab from './ScenarioLab.vue'
import { matchesQuery, downloadReport, scenarioFromText } from './reportTools'

const ChatAnswer = defineAsyncComponent(() => import('./ChatAnswer.vue'))
const samples = [
  { question: 'Выручка по регионам за ноябрь 2026', mode: 'report' },
  { question: 'Какая неделя была самая прибыльная?', mode: 'auto' },
  { question: 'Выручка за последний час по МСК', mode: 'auto' },
  { question: 'Заказы по часам за последние сутки', mode: 'auto' },
  { question: 'Сравни выручку за октябрь и ноябрь', mode: 'report' },
  { question: 'Выручка и средний чек по городам за ноябрь', mode: 'auto' },
  { question: 'Как увеличить продажи?', mode: 'report' },
  { question: 'Объясни средний чек на примере', mode: 'chat' },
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
const scenario = ref(null)
const lab = ref(null)

const metricSearch = ref('')
const metricCandidates = ref([])
const metricSearching = ref(false)
const metricSearchDone = ref(false)
async function findMetrics() {
  if (!metricSearch.value.trim() || metricSearching.value) return
  metricSearching.value = true
  error.value = ''
  metricSearchDone.value = false
  try {
    const data = await api('metrics/search?q=' + encodeURIComponent(metricSearch.value.trim()))
    metricCandidates.value = data.candidates
    metricSearchDone.value = true
  } catch (problem) {
    error.value = problem.message
  } finally {
    metricSearching.value = false
  }
}

const savedSearch = ref('')
const expanded = ref(false)
const filteredReports = computed(() => reports.value.filter(({ question, answer }) =>
  matchesQuery([question, answer.metric, answer.explain.period, answer.explain.filters].join(' '), savedSearch.value)))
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

function selectResult(entry) {
  scenario.value = null
  selected.value = entry
  history.value.unshift(entry)
  history.value.length = Math.min(history.value.length, 20)
}

async function explore(changes, detailed = false) {
  if (busy.value || !result.value?.plan) return
  const plan = { ...result.value.plan, ...changes }
  if ('dimension' in changes || changes.limit === 0) plan.rank = ''
  if ('dimension' in changes) plan.secondary = ''
  if ('metric_id' in changes) plan.more = []
  if ('start' in changes && !changes.from_time) plan.from_time = plan.until_time = ''
  busy.value = true
  error.value = ''
  try {
    const answer = await api('explore', { plan, detailed })
    selectResult({ question: answer.question, metricId: answer.metric_id, answer })
  } catch (problem) {
    error.value = problem.message
  } finally {
    busy.value = false
  }
}

async function ask(question, metricId = null, contextQuestion = null, preferLocal = false, requestMode = mode.value, previousPlan = null) {
  if (!question.trim() || busy.value) return
  section.value = 'analysis'
  busy.value = true
  error.value = ''
  input.value = ''
  try {
    const body = {
      question: question.trim(), metric_id: metricId, context_question: contextQuestion, prefer_local: preferLocal,
      mode: requestMode,
      previous_plan: previousPlan,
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
    selectResult(entry)
  } catch (problem) {
    input.value = question
    error.value = problem.message
  } finally {
    busy.value = false
  }
}

async function showScenario(params) {
  scenario.value = params
  await nextTick()
  const panel = lab.value?.$el
  if (panel) {
    panel.open = true
    panel.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }
}

function submit() {
  const params = mode.value === 'chat' ? null : scenarioFromText(input.value)
  if (params && canSimulate.value) {
    input.value = ''
    return showScenario(params)
  }
  const context = mode.value !== 'chat' && result.value?.reason === 'metric' ? selected.value.question : null
  return ask(input.value, null, context, false, mode.value, mode.value === 'chat' ? null : result.value?.plan)
}

function askSample(sample) {
  mode.value = 'auto'
  return ask(sample.question, null, null, false, sample.mode)
}

function view(entry) {
  scenario.value = null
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
      detailed: !!entry.answer.analysis,
    })
    entry.id = saved.id
    if (selected.value === entry) selected.value = { ...entry }
  } catch (problem) {
    error.value = problem.message
  } finally {
    saving.value = false
  }
}

const canSimulate = computed(() => result.value?.overview?.facts.some(f => f.metric === 'gross_profit' && f.current > 0))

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
        <button v-for="(entry, index) in history.slice(0, expanded ? 20 : 6)" :key="index" type="button"
          :disabled="busy" :aria-current="section === 'analysis' && selected?.answer === entry.answer ? 'true' : undefined" @click="view(entry)">
          {{ entry.question }}
        </button>
        <button v-if="history.length > 6" type="button" :aria-expanded="expanded" @click="expanded = !expanded">
          {{ expanded ? 'Свернуть' : 'Все запросы (' + history.length + ')' }}
        </button>
      </div>
      <p class="sidebar-footer"><span aria-hidden="true" :class="{ unknown: status?.status !== 'ok' }"></span>{{ status?.status === 'ok' ? 'PostgreSQL подключён' : 'Статус базы неизвестен' }}</p>
    </aside>

    <main>
      <header class="page-header">
        <div>
          <h1>{{ section === 'analysis' ? 'Анализ продаж' : 'Сохранённые отчёты' }}</h1>
          <p v-if="section === 'analysis'">Задай вопрос о продажах, сравни периоды или проверь идею в калькуляторе «Что если».</p>
        </div>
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
              <input id="question" v-model="input" type="text" maxlength="500"
                :placeholder="result?.plan && mode !== 'chat' ? 'Новый вопрос или уточнение, например «А по неделям?»' : 'Задай вопрос ассистенту'">
              <button type="submit" class="primary" :disabled="busy || !input.trim()">Спросить <span aria-hidden="true">→</span></button>
            </div>
          </form>
          <div class="samples" aria-label="Примеры вопросов">
            <button v-if="canSimulate && mode !== 'chat'" class="scenario-link" type="button" :disabled="busy"
              @click="showScenario({ price: -10, volume: 20, cost: 0 })">Что если дать скидку 10%, а заказы вырастут на 20%?</button>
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
              <div class="report-actions">
                <button v-if="periods.timed && !selected.id && !selected.question.includes(' · ')" type="button" class="outline"
                  @click="ask(selected.question, result.columns?.length ? null : selected.metricId, null, true, 'report')">↻ Обновить</button>
                <button v-if="result.chart?.labels.length || result.value != null" type="button" class="outline"
                  aria-label="Скачать отчёт в CSV" @click="downloadReport(result)">↓ CSV</button>
                <button type="button" class="outline" :disabled="saving || !!selected.id" @click="save">
                  {{ selected.id ? 'Сохранён' : saving ? 'Сохраняю…' : 'Сохранить' }}
                </button>
              </div>
            </div>
            <ReportControls v-if="result.plan" :key="selected.question + JSON.stringify(result.plan)" :report="result" @explore="explore" />
            <ReportVisualization :report="result" @explore="explore" />
            <button v-if="result.overview?.comparable && !analysis" class="text-button" type="button"
              @click="explore({}, true)">Что повлияло на выручку? Показать разбор →</button>
            <ScenarioLab v-if="canSimulate" ref="lab" :key="JSON.stringify(result.plan)" :scenario="scenario" :facts="result.overview.facts" />
          </section>
          <section class="card calculation">
            <h2>Как посчитано</h2>
            <dl>
              <dt>Формула</dt><dd>{{ periods.formula }}</dd>
              <template v-if="result.plan && catalog.length">
                <dt><label for="metric">Сменить показатель</label></dt>
                <dd><select id="metric" :value="result.plan.metric_id" @change="explore({metric_id: $event.target.value})">
                  <option v-for="metric in catalog" :key="metric.id" :value="metric.id">{{ metric.name }}</option>
                </select></dd>
              </template>
              <dt>Период</dt>
              <dd>
                {{ periods.period }}
                <small v-if="periods.assumed_period">{{ result.plan?.rank ? 'Вся доступная история' : 'Выбран по умолчанию' }}</small>
                <small v-if="periods.whole_periods">В рейтинг входят только полные периоды с заказами.</small>
                <small v-if="result.plan?.from_time">Московское время. Начало включено, конец исключён.</small>
                <small v-if="periods.coverage">{{ periods.coverage }}</small>
              </dd>
              <dt>Фильтры</dt><dd>{{ periods.filters }}</dd>
              <dt>Источник</dt><dd>{{ periods.source }}</dd>
              <template v-if="periods.demo && (periods.timed || result.plan?.end > '2026-12-10')">
                <dt>Демонстрационные данные</dt>
                <dd>Время заказов смоделировано. С 11.12.2026 PostgreSQL добавляет в выборку демозаказ каждые 5 минут.</dd>
              </template>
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
          <template v-if="status?.metric_catalog === 'postgres'">
            <form class="input-row" @submit.prevent="findMetrics">
              <input v-model="metricSearch" type="search" maxlength="500" aria-label="Поиск метрики по смыслу" placeholder="Например: средняя сумма покупки">
              <button class="outline" type="submit" :disabled="metricSearching || !metricSearch.trim()">{{ metricSearching ? 'Ищу…' : 'Найти' }}</button>
            </form>
            <p v-if="metricSearchDone" class="question">Ближайшие показатели по смыслу. Выберите подходящий и уточните период в отчёте.</p>
            <div v-if="metricSearchDone" class="metric-grid">
              <button v-for="candidate in metricCandidates" :key="candidate.id" type="button" :disabled="busy"
                @click="ask('Покажи показатель', candidate.id, null, true, 'report')">
                <strong>{{ candidate.name }}</strong><span>{{ candidate.description }}</span>
              </button>
            </div>
          </template>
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
        <template v-if="!loadingReports && reports.length">
          <input v-model="savedSearch" class="lookup" type="search" aria-label="Поиск в отчётах" placeholder="Вопрос, показатель, период или фильтр">
          <p role="status">Найдено {{ filteredReports.length }} из {{ reports.length }}</p>
        </template>
        <button v-for="report in filteredReports" v-show="!loadingReports" :key="report.id" type="button" :disabled="busy" @click="view(report)">
          <strong>{{ report.question }}</strong>
          <span>{{ report.answer.metric }} · {{ report.answer.explain.period }} · {{ report.answer.explain.filters }}</span>
        </button>
      </section>
    </main>
  </div>
</template>
