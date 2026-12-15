import type { ChallengeConfig, ChallengeProgress } from './types'

export function newChallenge(): ChallengeConfig {
  return { days: 14, input: 'confirm', rule: 'record', options: [], unit: '', lower: null, upper: null }
}

export function buildChallenge(draft: ChallengeConfig): ChallengeConfig {
  const rule = draft.input === 'confirm' ? 'record' : draft.rule
  const options = draft.input === 'choice'
    ? draft.options.map((option) => ({ ...option, label: option.label.trim() }))
    : []
  const numericBounds = draft.input === 'number' && rule === 'qualify'
  const lower = numericBounds ? draft.lower : null
  const upper = numericBounds ? draft.upper : null
  if (!Number.isInteger(draft.days) || draft.days < 1 || draft.days > 365) {
    throw new Error('挑战天数须为 1 至 365 的整数')
  }
  if (draft.input === 'choice' && (!options.length || options.some((option) => !option.label) ||
    new Set(options.map((option) => option.label)).size !== options.length)) {
    throw new Error('请填写打卡选项，选项名称不能重复')
  }
  if (draft.input === 'choice' && rule === 'qualify' && !options.some((option) => option.qualifies)) {
    throw new Error('请选择至少一个达标选项')
  }
  if (numericBounds && ((!lower && !upper) || [lower, upper].some((bound) => bound && !validChallengeNumber(bound.value)))) {
    throw new Error('请设置有效的数值上限或下限')
  }
  if (lower && upper && (Number(lower.value) > Number(upper.value) ||
    (Number(lower.value) === Number(upper.value) && !(lower.inclusive && upper.inclusive)))) {
    throw new Error('请设置包含有效数值的区间')
  }
  return { ...draft, rule, options, lower, upper, unit: draft.input === 'number' ? draft.unit.trim() : '' }
}

function validChallengeNumber(value: string) {
  return /^-?(?:\d+(?:\.\d{0,6})?|\.\d{1,6})$/.test(value.trim()) && Math.abs(Number(value)) < 1_000_000
}

export function validChallengeValue(config: ChallengeConfig | null | undefined, value: string) {
  if (!config || config.input === 'confirm') return true
  if (config.input === 'number') return validChallengeNumber(value)
  return config.options.some((option) => option.label === value)
}

export function challengeRuleLabel(config: ChallengeConfig) {
  if (config.rule === 'record') return `连续记录 ${config.days} 天`
  const bounds: string[] = []
  const unit = config.unit ? ` ${config.unit}` : ''
  if (config.lower) bounds.push(`${config.lower.inclusive ? '不低于' : '高于'} ${config.lower.value}${unit}`)
  if (config.upper) bounds.push(`${config.upper.inclusive ? '不高于' : '低于'} ${config.upper.value}${unit}`)
  const criteria = config.input === 'choice'
    ? config.options.filter((option) => option.qualifies).map((option) => option.label).join('、')
    : bounds.join('，且')
  return `连续达标 ${config.days} 天 · ${criteria}`
}

export function challengeProgressLabel(progress: ChallengeProgress) {
  return progress.completed ? '挑战已完成' : `连续 ${progress.days} / ${progress.target} 天`
}
