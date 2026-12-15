<script setup lang="ts">
import { useId } from 'vue'
import type { ChallengeConfig } from '../types'

const props = defineProps<{ config: ChallengeConfig; disabled?: boolean }>()
const value = defineModel<string>({ required: true })
const inputId = useId()
</script>

<template>
  <div v-if="props.config.input === 'choice'" class="field">
    <label :for="inputId">打卡结果</label>
    <select :id="inputId" v-model="value" class="native-input" :disabled="props.disabled">
      <option value="" disabled>请选择</option>
      <option v-for="option in props.config.options" :key="option.label" :value="option.label">{{ option.label }}</option>
    </select>
  </div>
  <div v-else-if="props.config.input === 'number'" class="field">
    <label :for="inputId">打卡数值{{ props.config.unit ? `（${props.config.unit}）` : '' }}</label>
    <input :id="inputId" v-model.trim="value" class="native-input" inputmode="decimal" maxlength="20" :disabled="props.disabled" />
  </div>
</template>
