<script setup lang="ts">
import { NButton } from 'naive-ui'
import type { ChallengeConfig } from '../types'

const config = defineModel<ChallengeConfig>({ required: true })
const bounds = [
  { key: 'lower', label: '下限', inclusive: '不低于', exclusive: '高于' },
  { key: 'upper', label: '上限', inclusive: '不高于', exclusive: '低于' },
] as const

function changeInput() {
  if (config.value.input === 'confirm') config.value.rule = 'record'
  if (config.value.input === 'choice' && !config.value.options.length) {
    config.value.options = [{ label: '', qualifies: true }, { label: '', qualifies: false }]
  }
}

function toggleBound(key: 'lower' | 'upper') {
  config.value[key] = config.value[key] ? null : { value: '', inclusive: true }
}
</script>

<template>
  <div class="field-row">
    <div class="field">
      <label for="challenge-days">目标天数</label>
      <input id="challenge-days" v-model.number="config.days" type="number" min="1" max="365" class="native-input" />
    </div>
    <div class="field">
      <label for="challenge-input">打卡方式</label>
      <select id="challenge-input" v-model="config.input" class="native-input" @change="changeInput">
        <option value="confirm">确认完成</option>
        <option value="choice">自定义单选</option>
        <option value="number">填写数值</option>
      </select>
    </div>
  </div>
  <div v-if="config.input !== 'confirm'" class="field">
    <label for="challenge-rule">计数规则</label>
    <select id="challenge-rule" v-model="config.rule" class="native-input">
      <option value="record">连续记录</option>
      <option value="qualify">连续达标</option>
    </select>
  </div>
  <div v-if="config.input === 'choice'" class="field">
    <label>打卡选项</label>
    <div v-for="(option, index) in config.options" :key="index" class="challenge-option">
      <input v-model="option.label" class="native-input" maxlength="100" :aria-label="`选项 ${index + 1}`" />
      <label v-if="config.rule === 'qualify'" class="challenge-check"><input v-model="option.qualifies" type="checkbox" /> 达标</label>
      <n-button tertiary :disabled="config.options.length < 2" @click="config.options.splice(index, 1)">删除</n-button>
    </div>
    <n-button secondary :disabled="config.options.length >= 20" @click="config.options.push({ label: '', qualifies: false })">添加选项</n-button>
  </div>
  <div v-if="config.input === 'number'" class="field">
    <label for="challenge-unit">单位（可选）</label>
    <input id="challenge-unit" v-model="config.unit" class="native-input" maxlength="20" placeholder="例如 kg、分钟" />
  </div>
  <template v-if="config.input === 'number' && config.rule === 'qualify'">
    <div v-for="bound in bounds" :key="bound.key" class="field">
      <label class="challenge-check">
        <input type="checkbox" :checked="Boolean(config[bound.key])" @change="toggleBound(bound.key)" /> 设置{{ bound.label }}
      </label>
      <div v-if="config[bound.key]" class="field-row">
        <select v-model="config[bound.key]!.inclusive" :aria-label="`${bound.label}比较方式`" class="native-input">
          <option :value="true">{{ bound.inclusive }}</option>
          <option :value="false">{{ bound.exclusive }}</option>
        </select>
        <input v-model="config[bound.key]!.value" :aria-label="`${bound.label}数值`" inputmode="decimal" maxlength="20" class="native-input" />
      </div>
    </div>
  </template>
  <p class="hint">每天记一次。漏一天，下次从第 1 天重新算。</p>
</template>

<style scoped>
.challenge-option {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 8px;
  align-items: center;
}
.challenge-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 44px;
  white-space: nowrap;
}
:deep(.n-button) { min-height: 44px; }
</style>
