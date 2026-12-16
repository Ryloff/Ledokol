<script setup>
import { computed, ref } from 'vue'
import { use } from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import VChart from 'vue-echarts'

use([BarChart, LineChart, GridComponent, TooltipComponent, CanvasRenderer])
const emit = defineEmits(['drill'])
const plot = ref(null)

const props = defineProps({
  chart: { type: Object, required: true },
  unit: { type: String, required: true },
})

const format = new Intl.NumberFormat('ru-RU')
const compact = new Intl.NumberFormat('ru-RU', { notation: 'compact', maximumFractionDigits: 1 })

function openBucket(event) {
  if (!props.chart.targets || !plot.value) return
  const bounds = event.currentTarget.getBoundingClientRect()
  const point = [event.clientX - bounds.left, event.clientY - bounds.top]
  if (!plot.value.containPixel({ gridIndex: 0 }, point)) return
  const [x, y] = plot.value.convertFromPixel({ gridIndex: 0 }, point)
  emit('drill', props.chart.kind === 'bar' ? y : x)
}

const options = computed(() => {
  const { kind, labels, values } = props.chart
  const horizontal = kind === 'bar'
  const category = {
    type: 'category',
    data: labels,
    inverse: horizontal,
    axisLine: { lineStyle: { color: '#e2e8eb' } },
    axisTick: { show: false },
    axisLabel: { color: '#50616a', hideOverlap: true, fontSize: 11 },
  }
  const numeric = {
    type: 'value',
    minInterval: props.unit === '%' ? 0.01 : 1,
    axisLabel: { color: '#50616a', hideOverlap: true, fontSize: 11, formatter: (value) => compact.format(value) },
    splitLine: { lineStyle: { color: '#e9eff0' } },
  }
  return {
    color: ['#107a64'],
    grid: { top: 15, right: 24, bottom: 10, left: 12, outerBoundsMode: 'auto' },
    tooltip: { trigger: 'axis', confine: true, renderMode: 'richText', valueFormatter: (value) => value == null ? '—' : format.format(value) + ' ' + props.unit },
    xAxis: horizontal ? numeric : category,
    yAxis: horizontal ? category : numeric,
    series: [{
      type: kind,
      data: values.map((value, i) => props.chart.partial?.[i] ? { value, itemStyle: { color: '#b57214' } } : value),
      cursor: props.chart.targets ? 'pointer' : 'default',
      ...(horizontal
        ? { barMaxWidth: 29, itemStyle: { borderRadius: [0, 5, 5, 0] } }
        : {
            showSymbol: values.length <= 18,
            symbol: 'circle',
            symbolSize: 7,
            itemStyle: { borderColor: '#ffffff', borderWidth: 1.5 },
            lineStyle: { width: 2.5 },
            areaStyle: { opacity: 0.08 },
          }),
    }],
  }
})
</script>

<template>
  <div class="chart" @click="openBucket">
    <VChart ref="plot" :option="options" autoresize aria-hidden="true" />
  </div>
</template>
