<script setup lang="ts">
import { NButton } from 'naive-ui'
import { scoringModeLabels, type ScoringDraft } from '../taskScoring'

const draft = defineModel<ScoringDraft>({ required: true })

function addTier() {
  draft.value.manualTiers.push({ name: '', points: 20 })
}
</script>

<template>
  <div class="field">
    <label for="task-scoring-mode">计分方式</label>
    <select id="task-scoring-mode" v-model="draft.mode" class="native-input">
      <option value="fixed">{{ scoringModeLabels.fixed }}</option>
      <option value="manual">{{ scoringModeLabels.manual }}</option>
    </select>
  </div>

  <div v-if="draft.mode === 'manual'" class="scoring-editor">
    <p class="hint">提交完成时手动选择一档，档位名称由家长自定义，系统不会根据时间自动判断。</p>

    <fieldset
      v-for="(tier, index) in draft.manualTiers"
      :key="`manual-${index}`"
      class="scoring-tier-editor"
    >
      <legend>第 {{ index + 1 }} 档</legend>
      <div class="field">
        <label :for="`task-tier-name-${index}`">档位名称</label>
        <input :id="`task-tier-name-${index}`" v-model="tier.name" class="native-input" maxlength="100" />
      </div>
      <div class="field tier-points">
        <label :for="`task-tier-points-${index}`">积分</label>
        <input
          :id="`task-tier-points-${index}`"
          v-model.number="tier.points"
          class="native-input"
          type="number"
          min="0"
          max="1000"
        />
      </div>
      <n-button
        v-if="draft.manualTiers.length > 1"
        class="parent-task-control"
        size="small"
        tertiary
        :aria-label="`删除第 ${index + 1} 档`"
        @click="draft.manualTiers.splice(index, 1)"
      >删除</n-button>
    </fieldset>
    <n-button
      class="parent-task-control add-tier"
      size="small"
      secondary
      @click="addTier"
    >添加一档</n-button>
  </div>
</template>

<style scoped>
.scoring-editor { display: grid; min-width: 0; gap: 8px; }
.scoring-tier-editor {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 8px;
  min-width: 0;
  margin: 0;
  padding: 4px 10px 10px;
  border: 1px solid var(--line);
  border-radius: calc(var(--radius) / 2);
}
.scoring-tier-editor legend { padding-inline: 4px; color: var(--muted); font-size: 12px; }
.scoring-tier-editor .field { flex: 1 1 140px; min-width: 0; }
.scoring-tier-editor .tier-points { flex: 0 1 76px; }
.add-tier { justify-self: start; }
</style>
