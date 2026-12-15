import type { ScoringTier, Task, TaskScoring, TaskType, TodayTask } from './types'

export const defaultFamilyTimezone = 'Asia/Shanghai'
export const scoringModeLabels: Record<TaskScoring['mode'], string> = {
  fixed: '固定积分',
  manual: '打卡时手动选档',
}

export function scoringFor(task: Task): TaskScoring {
  return task.scoring ?? { mode: 'fixed' }
}

export function taskPointsLabel(task: Task): string {
  if (task.challenge) return `挑战完成 +${task.points} 积分`
  const scoring = scoringFor(task)
  return scoring.mode === 'fixed' ? `+${task.points} 积分` : scoringModeLabels.manual
}

export function streakUnit(type: TaskType): string {
  return type === 'weekly' ? '周' : '天'
}

export function tierPointsLabel(tier: ScoringTier): string {
  return `${tier.label} · ${tier.points} 分`
}

export function canLogTask(task: TodayTask): boolean {
  return !task.challenge_progress?.completed && (Boolean(task.challenge_version) || (task.status !== 'done' && task.status !== 'pending'))
}

export type ScoringDraft = {
  mode: 'fixed' | 'manual'
  manualTiers: { name: string; points: number | '' }[]
}

export function newScoringDraft(scoring?: TaskScoring): ScoringDraft {
  return {
    mode: scoring?.mode ?? 'fixed',
    manualTiers: scoring?.mode === 'manual'
      ? scoring.tiers.map((tier) => ({ ...tier }))
      : [{ name: '', points: 20 }],
  }
}

export function validPoints(points: number | ''): points is number {
  return typeof points === 'number' && Number.isInteger(points) && points >= 0 && points <= 1000
}

export function buildScoring(draft: ScoringDraft): TaskScoring {
  if (draft.mode === 'fixed') return { mode: 'fixed' }
  if (!draft.manualTiers.length) throw new Error('至少设置一个档位')
  const names = new Set<string>()
  const tiers = draft.manualTiers.map(({ name: rawName, points }) => {
    const name = rawName.trim()
    if (!name) throw new Error('请填写每个档位的名称')
    if (names.has(name)) throw new Error('档位名称不能重复')
    if (!validPoints(points)) throw new Error('档位积分须为 0 至 1000 的整数')
    names.add(name)
    return { name, points }
  })
  return { mode: 'manual', tiers }
}

export function familyDateTime(timezone: string, value = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone,
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(value)
  const part = (type: Intl.DateTimeFormatPartTypes) => parts.find((entry) => entry.type === type)?.value
  return `${part('year')}-${part('month')}-${part('day')}T${part('hour')}:${part('minute')}`
}

// Work on calendar dates in UTC so browser timezone/DST cannot move a selected day.
export function offsetCalendarDate(date: string, days: number): string {
  const value = new Date(`${date}T00:00:00Z`)
  value.setUTCDate(value.getUTCDate() + days)
  return value.toISOString().slice(0, 10)
}

function isoWeekday(date: string): number {
  return new Date(`${date}T00:00:00Z`).getUTCDay() || 7
}

export function periodStartDate(type: TaskType, date: string): string {
  return type === 'weekly' ? offsetCalendarDate(date, 1 - isoWeekday(date)) : date
}

