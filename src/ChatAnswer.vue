<script setup>
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'

const props = defineProps({ text: { type: String, required: true } })
const markdown = new MarkdownIt({ html: false, linkify: false }).disable(['image'])
const content = computed(() => markdown.render(props.text))
</script>

<template>
  <div class="chat-answer" v-html="content"></div>
</template>
