<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  NButton,
  NInput,
  NModal,
  NSpin,
  useDialog,
  useMessage,
} from 'naive-ui'
import { api, ApiError } from '../api'
import { challengeProgressLabel, challengeRuleLabel, validChallengeValue } from '../challenges'
import ChallengeEntryInput from '../components/ChallengeEntryInput.vue'
import EmptyState from '../components/EmptyState.vue'
import ParentNav from '../components/ParentNav.vue'
import TaskScoringDetails from '../components/TaskScoringDetails.vue'
import TaskSubmitModal from '../components/TaskSubmitModal.vue'
import {
  canLogTask, defaultFamilyTimezone, familyDateTime, offsetCalendarDate,
  scoringFor, streakUnit, taskPointsLabel, tierPointsLabel,
} from '../taskScoring'
import type {
  ParentDashboard,
  ParentTaskCard,
  ParentTaskDepositBalance,
  Redemption,
  SavingsLock,
  Submission,
  Task,
  TaskSubmitOptions,
  TodayTask,
} from '../types'
import {
  formatDate,
  formatDateTime,
  lockStatusLabel,
  taskTypeLabel,
} from '../utils'

const dialog = useDialog()
const message = useMessage()

const dashboard = ref<ParentDashboard | null>(null)
const familyTimezone = computed(() => dashboard.value?.timezone ?? defaultFamilyTimezone)
const loading = ref(true)
const error = ref('')

const reviewOpen = ref(false)
const reviewKind = ref<'submission' | 'redemption'>('submission')
const reviewTarget = ref<Submission | Redemption | null>(null)
const reviewApprove = ref(true)
const reviewNote = ref('')
const reviewBusy = ref(false)

const quickOpen = ref(false)
const quickTaskId = ref<number | null>(null)
const quickTask = computed(() => dashboard.value?.today_tasks.find((task) => task.id === quickTaskId.value) ?? null)
const quickBusy = ref(false)
const quickLoggingId = ref<number | null>(null)

const backfillOpen = ref(false)
const backfillChildId = ref<number | null>(null)
const backfillTaskId = ref<number | null>(null)
const backfillTasks = ref<Task[]>([])
const backfillDate = ref('')
const backfillNote = ref('')
const backfillBusy = ref(false)
const backfillLoading = ref(false)
const backfillTierName = ref('')
const backfillTask = computed(() => backfillTasks.value.find((task) => task.id === backfillTaskId.value))
const backfillScoring = computed(() => backfillTask.value ? scoringFor(backfillTask.value) : null)

watch(backfillTaskId, () => {
  backfillTierName.value = ''
})

const parentTaskOpen = ref(false)
const parentTaskTarget = ref<ParentTaskCard | null>(null)
const parentTaskNote = ref('')
const parentChallengeValue = ref('')
const parentTaskBusy = ref(false)

function canCorrectParentTask(card: ParentTaskCard) {
  return card.task.challenge?.input === 'number' && Boolean(card.challenge_entry) && !card.challenge_progress?.completed
}

function openParentTask(card: ParentTaskCard) {
  if ((card.status !== 'todo' && !canCorrectParentTask(card)) || parentTaskBusy.value) return
  parentTaskTarget.value = card
  parentTaskNote.value = ''
  parentChallengeValue.value = card.challenge_entry?.value ?? ''
  parentTaskOpen.value = true
}

async function submitParentTask() {
  const card = parentTaskTarget.value
  if (!card || (card.status !== 'todo' && !canCorrectParentTask(card)) || parentTaskBusy.value ||
    !validChallengeValue(card.task.challenge, parentChallengeValue.value)) return
  parentTaskBusy.value = true
  try {
    const config = card.task.challenge
    const submission = await api.submitParentTask(card.task.id, parentTaskNote.value.trim(), {
      challenge_value: config && config.input !== 'confirm' ? parentChallengeValue.value : undefined,
      challenge_version: canCorrectParentTask(card) ? card.challenge_version ?? undefined : undefined,
    })
    if (card.period_key === submission.period_key) {
      card.status = 'done'
      card.reminded = false
    }
    parentTaskOpen.value = false
    message.success(submission.challenge_entry
      ? submission.points > 0 ? `挑战完成，${submission.points} 积分可存入` : '今天的挑战打卡已记录'
      : '已完成，积分可由你存入孩子的心愿罐')
    await load()
  } catch (err) {
    message.error(err instanceof Error ? err.message : '提交失败，请再试一次')
  } finally {
    parentTaskBusy.value = false
  }
}

const depositOpen = ref(false)
const depositTarget = ref<ParentTaskDepositBalance | null>(null)
const depositAmount = ref<number | ''>('')
const depositBusy = ref(false)
const canDeposit = computed(() => {
  const target = depositTarget.value
  const amount = depositAmount.value
  return target !== null && typeof amount === 'number' && Number.isSafeInteger(amount)
    && amount >= 1 && amount <= target.available_points
})

function openDeposit(balance: ParentTaskDepositBalance) {
  depositTarget.value = balance
  depositAmount.value = ''
  depositOpen.value = true
}

async function submitDeposit() {
  const target = depositTarget.value
  const amount = depositAmount.value
  if (!target || typeof amount !== 'number' || !canDeposit.value || depositBusy.value) return
  depositBusy.value = true
  try {
    await api.depositParentTaskPoints(target.child_id, amount, target.last_deposit_id)
    depositOpen.value = false
    message.success(`已为 ${target.child_name} 存入 ${amount} 积分`)
    await load()
  } catch (err) {
    message.error(err instanceof Error ? err.message : '存入失败，请再试一次')
    if (err instanceof ApiError && err.status === 409) {
      depositOpen.value = false
      await load()
    }
  } finally {
    depositBusy.value = false
  }
}

const adjustChildId = ref<number | null>(null)
const adjustDelta = ref<number | null>(null)
const adjustNote = ref('')
const adjusting = ref(false)

const pendingCount = computed(
  () =>
    (dashboard.value?.pending_submissions.length ?? 0) +
    (dashboard.value?.pending_redemptions.length ?? 0) +
    (dashboard.value?.pending_wish_count ?? 0),
)

const reviewTitle = computed(() =>
  reviewKind.value === 'submission'
    ? reviewApprove.value
      ? '通过这次任务提交'
      : '驳回这次任务提交'
    : reviewApprove.value
      ? '通过这次兑换申请'
      : '驳回这次兑换申请',
)

async function load() {
  loading.value = dashboard.value === null
  error.value = ''
  try {
    dashboard.value = await api.parentDashboard()
    if (
      !adjustChildId.value ||
      !dashboard.value.children.some(
        (child) => child.member.id === adjustChildId.value,
      )
    ) {
      adjustChildId.value = dashboard.value.children[0]?.member.id ?? null
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '家长台暂时打不开'
  } finally {
    loading.value = false
  }
}

onMounted(load)

function openReview(
  kind: 'submission' | 'redemption',
  target: Submission | Redemption,
  approve: boolean,
) {
  reviewKind.value = kind
  reviewTarget.value = target
  reviewApprove.value = approve
  reviewNote.value = ''
  reviewOpen.value = true
}

function targetTitle(target: Submission | Redemption | null) {
  if (!target) return ''
  if ('task_title' in target) return target.task_title
  return `${target.reward_emoji} ${target.reward_title}`
}

async function submitReview() {
  const target = reviewTarget.value
  if (!target) return
  reviewBusy.value = true
  try {
    if (reviewKind.value === 'submission') {
      await api.reviewSubmission(target.id, {
        approve: reviewApprove.value,
        note: reviewNote.value.trim(),
        challenge_version: 'challenge_entry' in target && target.challenge_entry ? target.submitted_at : undefined,
      })
    } else {
      await api.reviewRedemption(target.id, {
        approve: reviewApprove.value,
        note: reviewNote.value.trim(),
      })
    }
    message.success(reviewApprove.value ? '已通过' : '已驳回')
    reviewOpen.value = false
    await load()
  } catch (err) {
    message.error(err instanceof Error ? err.message : '操作失败，请再试一次')
    if (err instanceof ApiError && err.status === 409 && 'challenge_entry' in target && target.challenge_entry) {
      reviewOpen.value = false
      await load()
    }
  } finally {
    reviewBusy.value = false
  }
}

async function recordQuick(task: TodayTask, note: string, photo?: File | null, options?: TaskSubmitOptions) {
  const result = await api.submitTask(task.id, note || '家长代记', photo, options)
  const bonus = result.bonus_points > 0 ? `（另有连续奖励 ${result.bonus_points} 分）` : ''
  message.success(result.challenge_entry && result.points_awarded === 0
    ? `已记录 ${task.child_name} 的挑战打卡` : `已为 ${task.child_name} 记上 ${result.points_awarded} 分${bonus}`)
  quickOpen.value = false
  await load()
}

async function quickLog(task: TodayTask) {
  if (!canLogTask(task) || quickLoggingId.value !== null) return
  if (task.challenge || task.requires_photo || scoringFor(task).mode !== 'fixed') {
    quickTaskId.value = task.id
    quickOpen.value = true
    return
  }
  quickLoggingId.value = task.id
  try {
    await recordQuick(task, '家长代记')
  } catch (err) {
    message.error(err instanceof Error ? err.message : '代记失败，请再试一次')
  } finally {
    quickLoggingId.value = null
  }
}

async function submitQuick(note: string, photo: File | null, options: TaskSubmitOptions) {
  if (!quickTask.value || quickBusy.value) return
  quickBusy.value = true
  try {
    await recordQuick(quickTask.value, note, photo, options)
  } catch (err) {
    message.error(err instanceof Error ? err.message : '代记失败，请再试一次')
  } finally {
    quickBusy.value = false
  }
}

const backfillMinDate = ref('')
const backfillMaxDate = ref('')
const canBackfill = computed(() => {
  if (backfillBusy.value || backfillLoading.value || !backfillTask.value) return false
  if (!backfillDate.value || backfillDate.value < backfillMinDate.value || backfillDate.value > backfillMaxDate.value) return false
  if (backfillScoring.value?.mode === 'manual') return Boolean(backfillTierName.value)
  return true
})

async function loadBackfillTasks() {
  const childId = backfillChildId.value
  backfillTasks.value = []
  backfillTaskId.value = null
  if (!childId) return
  backfillLoading.value = true
  try {
    const rows = await api.tasks(childId)
    if (childId !== backfillChildId.value) return
    backfillTasks.value = rows.filter(
      (task) => task.task_type === 'daily' && task.active && !task.challenge,
    )
    backfillTaskId.value = backfillTasks.value[0]?.id ?? null
  } catch (err) {
    message.error(err instanceof Error ? err.message : '任务列表加载失败')
  } finally {
    if (childId === backfillChildId.value) backfillLoading.value = false
  }
}

function onBackfillChildChange() {
  void loadBackfillTasks()
}

function openBackfill() {
  const today = familyDateTime(familyTimezone.value).slice(0, 10)
  backfillMinDate.value = offsetCalendarDate(today, -7)
  backfillMaxDate.value = offsetCalendarDate(today, -1)
  backfillChildId.value = dashboard.value?.children[0]?.member.id ?? null
  backfillDate.value = backfillMaxDate.value
  backfillNote.value = ''
  backfillTierName.value = ''
  backfillOpen.value = true
  void loadBackfillTasks()
}

async function submitBackfill() {
  if (!canBackfill.value || !backfillTask.value) return
  const options = backfillScoring.value?.mode === 'manual'
    ? { tier_name: backfillTierName.value }
    : {}
  backfillBusy.value = true
  try {
    const result = await api.backfillTask(
      backfillTask.value.id,
      backfillDate.value,
      backfillNote.value.trim(),
      options,
    )
    message.success(
      `已补记 ${result.task_title}（${result.completed_on}）+${result.points_awarded} 分`,
    )
    backfillOpen.value = false
    await load()
  } catch (err) {
    message.error(err instanceof Error ? err.message : '补卡失败，请再试一次')
  } finally {
    backfillBusy.value = false
  }
}

function releaseLock(lock: SavingsLock) {
  dialog.warning({
    title: '释放锁定积分？',
    content: `将释放 ${lock.child_name} 为「${lock.reward_title}」锁定的 ${lock.amount} 积分。释放后这些积分会重新变成可用积分。`,
    positiveText: '释放',
    negativeText: '取消',
    onPositiveClick: async () => {
      try {
        await api.releaseSavings(lock.id)
        message.success('锁定积分已释放')
        await load()
      } catch (err) {
        message.error(err instanceof Error ? err.message : '释放失败')
      }
    },
  })
}

async function fulfill(redemption: Redemption) {
  try {
    await api.fulfillRedemption(redemption.id)
    message.success('已标记为线下兑现')
    await load()
  } catch (err) {
    message.error(err instanceof Error ? err.message : '操作失败')
  }
}

function taskStatus(task: TodayTask) {
  if (task.challenge_progress?.completed) return '挑战已完成'
  if (task.challenge && task.status === 'done') return '今日已打卡'
  if (task.status === 'done') return '已完成'
  if (task.status === 'pending') return '待审核'
  if (task.status === 'rejected') return '可重新提交'
  return '未完成'
}

async function adjustPoints() {
  if (!adjustChildId.value) {
    message.warning('先选择孩子')
    return
  }
  if (!adjustDelta.value) {
    message.warning('请输入要调整的积分，正数增加、负数扣减')
    return
  }
  if (!adjustNote.value.trim()) {
    message.warning('请写一句调整原因')
    return
  }
  adjusting.value = true
  try {
    await api.adjustPoints(
      adjustChildId.value,
      Number(adjustDelta.value),
      adjustNote.value.trim(),
    )
    message.success('积分已调整')
    adjustDelta.value = null
    adjustNote.value = ''
    await load()
  } catch (err) {
    message.error(err instanceof Error ? err.message : '调整失败')
  } finally {
    adjusting.value = false
  }
}
</script>

<template>
  <div v-if="loading" class="loading-state">
    <n-spin size="large" />
  </div>

  <main v-else class="parent-shell page-enter">
    <ParentNav />

    <header class="parent-title">
      <p class="eyebrow">FAMILY DESK</p>
      <h1>{{ dashboard?.family_name || '家庭' }}的家长台</h1>
      <p>
        {{ pendingCount > 0 ? `有 ${pendingCount} 件小事在等你确认。` : '今天暂时没有待审核的事，辛苦了。' }}
      </p>
    </header>

    <div v-if="error">
      <EmptyState emoji="🫙" title="家长台暂时打不开" :text="error" />
    </div>

    <template v-else-if="dashboard">
      <router-link
        v-if="dashboard.pending_wish_count > 0"
        to="/parent/wishes"
        class="panel wish-banner"
      >
        <span class="wish-banner-emoji">💌</span>
        <div class="wish-banner-copy">
          <strong>{{ dashboard.pending_wish_count }} 个孩子心愿等待定价</strong>
          <span>看看它们，也许能变成下一件值得期待的奖励。</span>
        </div>
        <span class="text-link">去处理 →</span>
      </router-link>

      <section class="panel">
        <div class="panel-head">
          <div>
            <h2>孩子们</h2>
            <p class="hint">积分、可用余额和本周获得</p>
          </div>
        </div>
        <div v-if="dashboard.children.length === 0">
          <EmptyState
            emoji="🌱"
            title="还没有孩子账号"
            text="去管理页添加一个孩子，开始使用心愿罐。"
          />
        </div>
        <div v-else class="child-summary-grid">
          <article
            v-for="child in dashboard.children"
            :key="child.member.id"
            class="child-summary"
          >
            <div class="face">{{ child.member.avatar }}</div>
            <div>
              <h3>{{ child.member.name }}</h3>
              <p>Lv.{{ child.level }} · 本周 +{{ child.week_earned }}</p>
              <div class="summary-stats">
                <span>余额 <strong>{{ child.balance }}</strong></span>
                <span>可用 <strong>{{ child.available }}</strong></span>
                <span>锁定 <strong>{{ child.locked }}</strong></span>
              </div>
            </div>
          </article>
        </div>
      </section>

      <div class="parent-grid">
        <section class="panel">
          <div class="panel-head">
            <div>
              <h2>待审核提交</h2>
              <p class="hint">孩子完成的任务</p>
            </div>
            <span class="pill amber">{{ dashboard.pending_submissions.length }}</span>
          </div>
          <div v-if="dashboard.pending_submissions.length === 0">
            <EmptyState emoji="✅" title="没有待审核的提交" />
          </div>
          <div v-else class="review-list">
            <article
              v-for="submission in dashboard.pending_submissions"
              :key="submission.id"
              class="review-card"
            >
              <h3>{{ submission.task_title }}</h3>
              <p>
                {{ submission.child_name }} ·
                {{ formatDateTime(submission.submitted_at) }}
              </p>
              <p v-if="submission.challenge_entry">挑战记录<template v-if="submission.challenge_entry.value !== null"> · {{ submission.challenge_entry.value }}</template> · {{ submission.challenge_entry.qualifies ? '符合计数条件' : '未达标' }}</p>
              <p v-if="submission.scoring_tier" class="review-tier">提交档位：{{ tierPointsLabel(submission.scoring_tier) }}</p>
                      <p v-if="submission.note">“{{ submission.note }}”</p>
              <img
                v-if="submission.photo_url"
                :src="submission.photo_url"
                class="review-photo"
                alt="任务照片"
              />
              <div class="review-actions">
                <n-button
                  size="small"
                  type="primary"
                  secondary
                  @click="openReview('submission', submission, true)"
                >
                  通过
                </n-button>
                <n-button
                  size="small"
                  tertiary
                  @click="openReview('submission', submission, false)"
                >
                  驳回
                </n-button>
              </div>
            </article>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div>
              <h2>待审核兑换</h2>
              <p class="hint">通过时会扣积分和库存</p>
            </div>
            <span class="pill teal">{{ dashboard.pending_redemptions.length }}</span>
          </div>
          <div v-if="dashboard.pending_redemptions.length === 0">
            <EmptyState emoji="🎁" title="没有待审核的兑换" />
          </div>
          <div v-else class="review-list">
            <article
              v-for="redemption in dashboard.pending_redemptions"
              :key="redemption.id"
              class="review-card redemption"
            >
              <h3>{{ redemption.reward_emoji }} {{ redemption.reward_title }}</h3>
              <p>
                {{ redemption.child_name }} · {{ redemption.cost_points }} 积分 ·
                {{ formatDateTime(redemption.requested_at) }}
              </p>
              <div class="review-actions">
                <n-button
                  size="small"
                  type="primary"
                  secondary
                  @click="openReview('redemption', redemption, true)"
                >
                  通过
                </n-button>
                <n-button
                  size="small"
                  tertiary
                  @click="openReview('redemption', redemption, false)"
                >
                  驳回
                </n-button>
              </div>
            </article>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div>
              <h2>待线下兑现</h2>
              <p class="hint">已经扣分，等待把奖励给孩子</p>
            </div>
            <span class="pill">{{ dashboard.unfulfilled_redemptions.length }}</span>
          </div>
          <div v-if="dashboard.unfulfilled_redemptions.length === 0">
            <EmptyState emoji="📦" title="没有待兑现的奖励" />
          </div>
          <div v-else class="review-list">
            <article
              v-for="redemption in dashboard.unfulfilled_redemptions"
              :key="redemption.id"
              class="review-card redemption"
            >
              <h3>{{ redemption.reward_emoji }} {{ redemption.reward_title }}</h3>
              <p>{{ redemption.child_name }} · {{ redemption.cost_points }} 积分</p>
              <div class="review-actions">
                <n-button size="small" type="primary" @click="fulfill(redemption)">
                  标记已兑现
                </n-button>
              </div>
            </article>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div>
              <h2>我的家长任务</h2>
              <p class="hint">已获得的积分可存入孩子的心愿罐。</p>
            </div>
          </div>
          <div v-if="dashboard.parent_task_deposit_balances?.length" class="review-list deposit-list">
            <article
              v-for="balance in dashboard.parent_task_deposit_balances"
              :key="balance.child_id"
              class="review-card deposit-row"
            >
              <div>
                <h3>{{ balance.child_name }}</h3>
                <p>可存入 <strong>{{ balance.available_points }}</strong> 分</p>
              </div>
              <n-button
                class="parent-task-control"
                type="primary"
                @click="openDeposit(balance)"
              >存入积分</n-button>
            </article>
          </div>
          <p v-if="!dashboard.parent_tasks?.length" class="muted">当前没有分配给你的家长任务。</p>
          <div v-else class="review-list">
            <article
              v-for="card in dashboard.parent_tasks"
              :key="`${card.task.id}:${card.period_key}`"
              class="review-card"
            >
              <h3>{{ card.task.title }}</h3>
              <p v-if="card.task.description">{{ card.task.description }}</p>
              <p>
                {{ card.task.child_name }} · {{ card.challenge_progress ? challengeProgressLabel(card.challenge_progress) : taskTypeLabel(card.task.task_type) }}
                <template v-if="card.challenge_progress"> · 挑战奖励 {{ card.task.points }} 分</template>
                <template v-else-if="card.status === 'todo'"> · +{{ card.task.points }} 积分</template>
              </p>
              <p v-if="card.task.challenge">{{ challengeRuleLabel(card.task.challenge) }}</p>
              <p v-if="card.challenge_entry && card.challenge_entry.value !== null">今天记录 {{ card.challenge_entry.value }} {{ card.task.challenge?.unit }}<template v-if="!card.challenge_entry.qualifies"> · 未达标</template></p>
              <div class="review-actions">
                <span v-if="card.status === 'todo' && card.reminded" class="pill amber">孩子已提醒</span>
                <n-button
                  v-if="card.status === 'todo' || canCorrectParentTask(card)"
                  class="parent-task-control"
                  type="primary"
                  secondary
                  @click="openParentTask(card)"
                >{{ canCorrectParentTask(card) ? '更正记录' : card.challenge_progress ? '打卡' : '提交并完成' }}</n-button>
                <span v-else class="pill" :class="card.status === 'done' ? 'teal' : 'amber'">
                  {{ card.challenge_progress?.completed ? '已获得挑战积分' : card.status === 'done' ? (card.challenge_progress ? '今日已打卡' : '已完成') : '待完成' }}
                </span>
              </div>
            </article>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div>
              <h2>今日任务 · 快速代记</h2>
              <p class="hint">家长代记立即通过，分档任务按当次档位记分</p>
            </div>
            <n-button size="small" secondary @click="openBackfill">
              补卡
            </n-button>
          </div>
          <div v-if="dashboard.today_tasks.length === 0">
            <EmptyState emoji="🌤️" title="今天没有安排任务" />
          </div>
          <div v-else class="quick-grid">
            <div
              v-for="task in dashboard.today_tasks"
              :key="task.id"
              class="quick-card"
            >
              <div class="quick-task-main">
                <strong>{{ task.title }}</strong>
                <span>
                  {{ task.child_name }} · {{ task.challenge_progress ? challengeProgressLabel(task.challenge_progress) : taskTypeLabel(task.task_type) }}
                  <template v-if="task.challenge"> · 挑战奖励 {{ task.points }} 分</template>
                  <template v-else-if="!task.submitted_tier && scoringFor(task).mode === 'fixed'"> · +{{ task.points }} 分</template>
                  <template v-if="task.task_type !== 'once' && task.streak_days > 0">
                    · 已连续 {{ task.streak_days }} {{ streakUnit(task.task_type) }}
                  </template>
                  <template v-if="task.bonus_active"> · 连续奖励生效</template>
                  <template v-if="task.status === 'rejected'"> · 上次已驳回</template>
                </span>
                <span v-if="task.challenge">{{ challengeRuleLabel(task.challenge) }}</span>
                <TaskScoringDetails v-else :task="task" />
              </div>
              <n-button
                v-if="canLogTask(task)"
                class="parent-task-control"
                size="small"
                type="primary"
                secondary
                :loading="quickLoggingId === task.id"
                :disabled="quickLoggingId !== null && quickLoggingId !== task.id"
                @click="quickLog(task)"
              >
                {{ task.challenge_version ? '更正记录' : '代记' }}
              </n-button>
              <span v-else class="pill" :class="task.status === 'done' ? 'teal' : 'amber'">
                {{ taskStatus(task) }}
              </span>
            </div>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div>
              <h2>心愿锁定</h2>
              <p class="hint">只有家长可以释放</p>
            </div>
            <span class="pill teal">{{ dashboard.active_locks.length }}</span>
          </div>
          <div v-if="dashboard.active_locks.length === 0">
            <EmptyState emoji="🔒" title="还没有锁定储蓄" />
          </div>
          <div v-else class="review-list">
            <article
              v-for="lock in dashboard.active_locks"
              :key="lock.id"
              class="review-card redemption"
            >
              <h3>{{ lock.reward_title }}</h3>
              <p>
                {{ lock.child_name }} · 锁定 {{ lock.amount }} 积分 ·
                {{ formatDate(lock.created_at) }}
              </p>
              <p class="muted" style="font-size: 11px">
                {{ lockStatusLabel(lock.status) }} · {{ lock.note || '为长期心愿储蓄' }}
              </p>
              <div class="review-actions">
                <n-button size="small" tertiary @click="releaseLock(lock)">
                  释放锁定
                </n-button>
              </div>
            </article>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div>
              <h2>手动调整积分</h2>
              <p class="hint">备注必填；调整后不能低于已锁定积分</p>
            </div>
          </div>
          <div v-if="dashboard.children.length === 0">
            <EmptyState emoji="🌱" title="还没有孩子账号" />
          </div>
          <div v-else class="modal-form">
            <div class="field">
              <label>孩子</label>
              <select v-model="adjustChildId" class="native-input">
                <option
                  v-for="child in dashboard.children"
                  :key="child.member.id"
                  :value="child.member.id"
                >
                  {{ child.member.avatar }} {{ child.member.name }}
                </option>
              </select>
            </div>
            <div class="field">
              <label>调整积分（正数增加，负数扣减）</label>
              <input
                v-model.number="adjustDelta"
                type="number"
                class="native-input"
                placeholder="例如：10 或 -5"
              />
            </div>
            <div class="field">
              <label>备注</label>
              <n-input
                v-model:value="adjustNote"
                maxlength="200"
                placeholder="例如：主动帮忙做家务"
              />
            </div>
            <n-button type="primary" :loading="adjusting" @click="adjustPoints">
              确认调整
            </n-button>
          </div>
        </section>
      </div>
    </template>

    <TaskSubmitModal
      v-model:show="quickOpen"
      :task="quickTask"
      :busy="quickBusy"
      :timezone="familyTimezone"
      parent
      @submit="submitQuick"
    />

    <n-modal
      v-model:show="backfillOpen"
      preset="card"
      :style="{ width: 'min(520px, 92vw)' }"
      title="补卡 · 补记漏掉的每日任务"
      :mask-closable="!backfillBusy"
      :closable="!backfillBusy"
    >
      <div class="modal-form">
        <p class="muted">
          补记等同于家长代记，立即通过并计入对应日期的连续完成；只能补最近 7 天。
        </p>
        <div class="field">
          <label>孩子</label>
          <select
            v-model="backfillChildId"
            class="native-input"
            :disabled="backfillBusy"
            @change="onBackfillChildChange"
          >
            <option
              v-for="child in dashboard?.children ?? []"
              :key="child.member.id"
              :value="child.member.id"
            >
              {{ child.member.avatar }} {{ child.member.name }}
            </option>
          </select>
        </div>
        <div class="field">
          <label>任务</label>
          <select
            v-model="backfillTaskId"
            class="native-input"
            :disabled="backfillBusy || backfillLoading || !backfillTasks.length"
          >
            <option
              v-for="task in backfillTasks"
              :key="task.id"
              :value="task.id"
            >
              {{ task.title }} · {{ taskPointsLabel(task) }}
            </option>
          </select>
          <p v-if="backfillLoading" class="hint">正在加载任务…</p>
          <p v-else-if="!backfillTasks.length" class="hint">
            这个孩子目前没有可补记的每日任务。
          </p>
        </div>
        <div class="field">
          <label>完成日期</label>
          <input
            v-model="backfillDate"
            type="date"
            class="native-input"
            :min="backfillMinDate"
            :max="backfillMaxDate"
            :disabled="backfillBusy"
          />
          <p class="hint">
            只能补记最近 7 天（不含今天）内、任务适用且未暂停的日期。
          </p>
        </div>
        <div v-if="backfillScoring?.mode === 'manual'" class="field">
          <label for="backfill-tier">完成档位</label>
          <select id="backfill-tier" v-model="backfillTierName" class="native-input" :disabled="backfillBusy" required>
            <option value="" disabled>请选择一档</option>
            <option v-for="tier in backfillScoring.tiers" :key="tier.name" :value="tier.name">
              {{ tier.name }} · {{ tier.points }} 分
            </option>
          </select>
        </div>
        <div class="field">
          <label>备注（可选）</label>
          <n-input
            v-model:value="backfillNote"
            maxlength="500"
            placeholder="例如：昨晚完成了，忘记代记"
          />
        </div>
        <n-button
          type="primary"
          :loading="backfillBusy"
          :disabled="!canBackfill"
          @click="submitBackfill"
        >
          确认补记
        </n-button>
      </div>
    </n-modal>

    <n-modal
      v-model:show="parentTaskOpen"
      preset="card"
      :style="{ width: 'min(500px, 92vw)' }"
      title="提交家长任务"
      :mask-closable="!parentTaskBusy"
      :close-on-esc="!parentTaskBusy"
      :closable="false"
    >
      <div v-if="parentTaskTarget" class="modal-form">
        <p><strong>{{ parentTaskTarget.task.title }}</strong></p>
        <p v-if="parentTaskTarget.task.challenge" class="muted">{{ challengeRuleLabel(parentTaskTarget.task.challenge) }} · 挑战奖励 {{ parentTaskTarget.task.points }} 分</p>
        <p v-else class="muted">提交后任务即完成，你可为 {{ parentTaskTarget.task.child_name }} 存入这笔任务积分（{{ parentTaskTarget.task.points }} 分）。</p>
        <ChallengeEntryInput v-if="parentTaskTarget.task.challenge" v-model="parentChallengeValue" :config="parentTaskTarget.task.challenge" :disabled="parentTaskBusy" />
        <div class="field">
          <label for="parent-task-note">备注（可选）</label>
          <n-input
            v-model:value="parentTaskNote"
            :input-props="{ id: 'parent-task-note' }"
            type="textarea"
            :autosize="{ minRows: 2, maxRows: 4 }"
            maxlength="200"
          />
        </div>
      </div>
      <template #footer>
        <div class="modal-footer">
          <n-button class="parent-task-control" :disabled="parentTaskBusy" @click="parentTaskOpen = false">取消</n-button>
          <n-button class="parent-task-control" type="primary" :loading="parentTaskBusy" :disabled="!validChallengeValue(parentTaskTarget?.task.challenge, parentChallengeValue)" @click="submitParentTask">
            {{ parentTaskTarget?.task.challenge ? '保存打卡' : '提交并完成' }}
          </n-button>
        </div>
      </template>
    </n-modal>

    <n-modal
      v-model:show="depositOpen"
      preset="card"
      :style="{ width: 'min(440px, 92vw)' }"
      title="存入积分"
      :mask-closable="!depositBusy"
      :close-on-esc="!depositBusy"
      :closable="false"
    >
      <form v-if="depositTarget" id="parent-task-deposit" class="modal-form" @submit.prevent="submitDeposit">
        <p>给 <strong>{{ depositTarget.child_name }}</strong> 存入积分，当前可存入 {{ depositTarget.available_points }} 分。</p>
        <div class="field">
          <label for="parent-task-deposit-amount">存入金额（分）</label>
          <input
            id="parent-task-deposit-amount"
            v-model.number="depositAmount"
            class="native-input parent-task-control"
            type="number"
            inputmode="numeric"
            min="1"
            :max="depositTarget.available_points"
            step="1"
            required
            :disabled="depositBusy"
          />
        </div>
      </form>
      <template #footer>
        <div class="modal-footer">
          <n-button class="parent-task-control" :disabled="depositBusy" @click="depositOpen = false">取消</n-button>
          <n-button
            class="parent-task-control"
            type="primary"
            attr-type="submit"
            form="parent-task-deposit"
            :disabled="!canDeposit || depositBusy"
            :loading="depositBusy"
          >确认存入</n-button>
        </div>
      </template>
    </n-modal>

    <n-modal
      v-model:show="reviewOpen"
      preset="card"
      :style="{ width: 'min(500px, 92vw)' }"
      :title="reviewTitle"
      :mask-closable="!reviewBusy"
    >
      <div class="modal-form">
        <p class="muted" style="font-size: 13px">
          {{ targetTitle(reviewTarget) }}
        </p>
        <template v-if="reviewTarget && 'task_title' in reviewTarget">
          <p v-if="reviewTarget.challenge_entry">挑战记录<template v-if="reviewTarget.challenge_entry.value !== null"> · {{ reviewTarget.challenge_entry.value }}</template> · {{ reviewTarget.challenge_entry.qualifies ? '符合计数条件' : '未达标' }}</p>
          <p v-if="reviewTarget.scoring_tier" class="review-tier">
            提交档位：{{ tierPointsLabel(reviewTarget.scoring_tier) }}（按提交时的档位审核）
          </p>
        </template>
        <div class="field">
          <label>评语（可选）</label>
          <n-input
            v-model:value="reviewNote"
            type="textarea"
            :autosize="{ minRows: 2, maxRows: 4 }"
            maxlength="500"
            show-count
            placeholder="例如：读得很认真，继续保持"
          />
        </div>
      </div>
      <template #footer>
        <div class="modal-footer">
          <n-button :disabled="reviewBusy" @click="reviewOpen = false">
            取消
          </n-button>
          <n-button
            :type="reviewApprove ? 'primary' : 'error'"
            :loading="reviewBusy"
            @click="submitReview"
          >
            {{ reviewApprove ? '确认通过' : '确认驳回' }}
          </n-button>
        </div>
      </template>
    </n-modal>
  </main>
</template>

<style scoped>
.quick-card { flex-wrap: wrap; }
.quick-task-main { flex: 1 1 160px; min-width: 0; overflow-wrap: anywhere; }
.review-tier { color: var(--teal); font-weight: 700; overflow-wrap: anywhere; }

.deposit-list {
  margin-bottom: 12px;
}

.deposit-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  background: var(--teal-soft);
}
</style>
