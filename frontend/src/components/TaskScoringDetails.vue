<script setup lang="ts">
import { computed } from 'vue'
import { scoringFor, tierPointsLabel } from '../taskScoring'
import type { TodayTask } from '../types'

const props = defineProps<{ task: TodayTask }>()
const scoring = computed(() => scoringFor(props.task))
const options = computed(() => scoring.value.mode === 'manual'
  ? scoring.value.tiers.map(({ name, points }) => ({ label: name, points }))
  : [])
const canShowOptions = computed(() => props.task.status === 'todo' || props.task.status === 'rejected')
</script>

<template>
  <span v-if="task.submitted_tier || (canShowOptions && options.length)" class="scoring-details">
    <span v-if="task.submitted_tier" class="scoring-selection">
      {{ task.status === 'rejected' ? '上次所选' : '提交档位' }}：{{ tierPointsLabel(task.submitted_tier) }}
    </span>
    <span v-if="canShowOptions && options.length" class="scoring-options" aria-label="积分档位">
      可选：
      <span v-for="tier in options" :key="tier.label" class="pill">{{ tierPointsLabel(tier) }}</span>
    </span>
  </span>
</template>

<style scoped>
.scoring-details {
  display: grid;
  gap: 4px;
  margin-top: 6px;
  font-size: 12px;
  overflow-wrap: anywhere;
}

.scoring-details .scoring-selection { color: var(--teal); font-weight: 700; }
.scoring-options { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
.scoring-options .pill { white-space: normal; }
</style>
