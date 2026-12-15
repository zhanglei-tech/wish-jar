<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { NButton, NInput, NModal } from 'naive-ui'
import { challengeRuleLabel, validChallengeValue } from '../challenges'
import ChallengeEntryInput from './ChallengeEntryInput.vue'
import TaskScoringDetails from './TaskScoringDetails.vue'
import { canLogTask, scoringFor } from '../taskScoring'
import type { TaskSubmitOptions, TodayTask } from '../types'

const props = withDefaults(
  defineProps<{
    show: boolean
    task: TodayTask | null
    busy?: boolean
    parent?: boolean
  }>(),
  {
    busy: false,
    parent: false,
  },
)

const emit = defineEmits<{
  'update:show': [value: boolean]
  submit: [note: string, photo: File | null, options: TaskSubmitOptions]
}>()

const note = ref('')
const photo = ref<File | null>(null)
const photoName = ref('')
const fileError = ref('')
const fileInput = ref<HTMLInputElement | null>(null)
const tierName = ref('')
const challengeValue = ref('')
const scoring = computed(() => props.task ? scoringFor(props.task) : null)

const canSubmit = computed(() => {
  const task = props.task
  if (props.busy || !task || !canLogTask(task)) return false
  if (task.requires_photo && !photo.value && !task.challenge_version) return false
  if (!validChallengeValue(task.challenge, challengeValue.value)) return false
  if (scoring.value?.mode === 'manual' && !scoring.value.tiers.some((tier) => tier.name === tierName.value)) return false
  return true
})

watch(
  () => props.show,
  (visible) => {
    if (visible) {
      note.value = ''
      photo.value = null
      photoName.value = ''
      fileError.value = ''
      tierName.value = ''
      challengeValue.value = props.task?.challenge_version ? props.task.challenge_entry?.value ?? '' : ''
    }
  },
  { immediate: true },
)

function handleShow(value: boolean) {
  if (!value && !props.busy) emit('update:show', false)
}

function choosePhoto() {
  fileInput.value?.click()
}

function onFileChange(event: Event) {
  const target = event.target as HTMLInputElement
  const file = target.files?.[0] ?? null
  fileError.value = ''
  if (!file) {
    photo.value = null
    photoName.value = ''
    return
  }
  const allowed = ['image/jpeg', 'image/png', 'image/webp']
  if (!allowed.includes(file.type)) {
    fileError.value = '请选择 JPG、PNG 或 WebP 照片'
    photo.value = null
    photoName.value = ''
    return
  }
  if (file.size > 5 * 1024 * 1024) {
    fileError.value = '照片不能超过 5MB'
    photo.value = null
    photoName.value = ''
    return
  }
  photo.value = file
  photoName.value = file.name
}

function submit() {
  if (!canSubmit.value) return
  const options: TaskSubmitOptions = {}
  if (scoring.value?.mode === 'manual') options.tier_name = tierName.value
  if (props.task?.challenge && props.task.challenge.input !== 'confirm') options.challenge_value = challengeValue.value
  if (props.task?.challenge_version) options.challenge_version = props.task.challenge_version
  emit('submit', note.value.trim(), photo.value, options)
}
</script>

<template>
  <n-modal
    :show="props.show"
    preset="card"
    :style="{ width: 'min(520px, 92vw)' }"
    :mask-closable="!props.busy"
    :closable="!props.busy"
    @update:show="handleShow"
  >
    <div class="modal-form">
      <div class="form-heading">
        <h2>{{ props.task?.title || '记录完成' }}</h2>
        <p v-if="props.task?.challenge">{{ challengeRuleLabel(props.task.challenge) }} · 完成后 +{{ props.task.points }} 积分</p>
        <p v-else-if="props.task && scoring?.mode === 'fixed'">
          完成后可获得 <strong>+{{ props.task.points }} 积分</strong>
          <span v-if="props.task.requires_photo"> · 需要一张照片凭证</span>
        </p>
        <p v-else-if="scoring?.mode === 'manual'" class="hint">
          请按这次完成情况手动选择一档，提交后将按所选档位审核。
        </p>
        <TaskScoringDetails v-if="props.task" :task="props.task" />
      </div>

      <ChallengeEntryInput v-if="props.task?.challenge" v-model="challengeValue" :config="props.task.challenge" :disabled="props.busy" />

      <div v-if="scoring?.mode === 'manual'" class="field">
        <label for="task-submit-tier">完成档位</label>
        <select id="task-submit-tier" v-model="tierName" class="native-input" :disabled="props.busy">
          <option value="" disabled>请选择一档</option>
          <option v-for="tier in scoring.tiers" :key="tier.name" :value="tier.name">
            {{ tier.name }} · {{ tier.points }} 分
          </option>
        </select>
        <p v-if="tierName" class="hint">本次将按“{{ tierName }} · {{ scoring.tiers.find((tier) => tier.name === tierName)?.points }} 分”提交。</p>
      </div>

      <div class="field">
        <label>想说的话（可选）</label>
        <n-input
          v-model:value="note"
          type="textarea"
          :autosize="{ minRows: 2, maxRows: 4 }"
          maxlength="500"
          show-count
          placeholder="例如：今天读了 25 分钟，讲了一个很有趣的故事"
        />
      </div>

      <div v-if="props.task?.requires_photo" class="field">
        <label>照片凭证</label>
        <input
          ref="fileInput"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          style="display: none"
          @change="onFileChange"
        />
        <n-button secondary type="primary" @click="choosePhoto">
          {{ photo ? '换一张照片' : '选择照片' }}
        </n-button>
        <span class="muted" style="font-size: 12px">
          {{ photoName || 'JPG / PNG / WebP，不超过 5MB' }}
        </span>
        <span v-if="fileError" class="login-error">{{ fileError }}</span>
      </div>
    </div>

    <template #footer>
      <div class="modal-footer">
        <n-button :disabled="props.busy" @click="emit('update:show', false)">
          取消
        </n-button>
        <n-button
          type="primary"
          :loading="props.busy"
          :disabled="!canSubmit"
          @click="submit"
        >
          提交完成
        </n-button>
      </div>
    </template>
  </n-modal>
</template>
