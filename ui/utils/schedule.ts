// Helpers for schedule triggers in the editor. The engine is the authority on what a trigger means
// (POST /schedules/preview); these only build trigger text from the editor's controls and read it back.

export type TriggerMode = 'cron' | 'every' | 'once'
export type EveryUnit = 'm' | 'h' | 'd'

export interface TriggerParts {
  mode: TriggerMode
  cron: string
  everyN: number
  everyUnit: EveryUnit
  once: string // `YYYY-MM-DD HH:mm`, local to the schedule's time zone
}

export const CRON_PRESETS: { label: string; cron: string }[] = [
  { label: 'Every 5 minutes', cron: '*/5 * * * *' },
  { label: 'Every 15 minutes', cron: '*/15 * * * *' },
  { label: 'Hourly', cron: '0 * * * *' },
  { label: 'Daily 09:00', cron: '0 9 * * *' },
  { label: 'Weekdays 09:00', cron: '0 9 * * 1-5' },
  { label: 'Mondays 08:00', cron: '0 8 * * 1' },
  { label: 'Monthly, 1st 06:00', cron: '0 6 1 * *' },
  { label: 'Midnight', cron: '0 0 * * *' },
]

const SHORTCUT_CRON: Record<string, string> = {
  '@yearly': '0 0 1 1 *', '@annually': '0 0 1 1 *', '@monthly': '0 0 1 * *', '@weekly': '0 0 * * 0',
  '@daily': '0 0 * * *', '@midnight': '0 0 * * *', '@hourly': '0 * * * *',
}

function pad(n: number) {
  return String(n).padStart(2, '0')
}

/** `YYYY-MM-DD HH:mm` for a Date's local fields. */
export function wallText(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** A Date whose local fields are the given wall time (for the date picker). */
export function wallDate(text: string): Date | null {
  const m = text.match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?/)
  if (!m) return null
  return new Date(+m[1]!, +m[2]! - 1, +m[3]!, +(m[4] ?? 0), +(m[5] ?? 0))
}

export function defaultParts(now = new Date()): TriggerParts {
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 9, 0)
  return { mode: 'cron', cron: '0 9 * * 1-5', everyN: 15, everyUnit: 'm', once: wallText(tomorrow) }
}

/** Read trigger text back into the editor's controls. */
export function splitTrigger(text: string, base: TriggerParts = defaultParts()): TriggerParts {
  const t = text.trim().replace(/\s+/g, ' ')
  const low = t.toLowerCase()
  if (low.startsWith('@every')) {
    const m = low.slice(6).replace(/\s/g, '').match(/^(\d+)([mhd])$/)
    if (m) return { ...base, mode: 'every', everyN: +m[1]!, everyUnit: m[2] as EveryUnit }
    return { ...base, mode: 'cron', cron: t } // e.g. 1h30m: keep as text
  }
  if (low.startsWith('@once')) return { ...base, mode: 'once', once: t.slice(5).trim().replace('T', ' ') }
  if (SHORTCUT_CRON[low]) return { ...base, mode: 'cron', cron: SHORTCUT_CRON[low]! }
  return { ...base, mode: 'cron', cron: t }
}

/** Build trigger text from the editor's controls. */
export function joinTrigger(p: TriggerParts): string {
  if (p.mode === 'every') return `@every ${Math.max(1, Math.floor(p.everyN || 1))}${p.everyUnit}`
  if (p.mode === 'once') return `@once ${p.once}`
  return p.cron.trim().replace(/\s+/g, ' ')
}

/** Time until an instant: `in 5 min`, `in 3 h`, `in 2 d`, or `due now`. */
export function until(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return '—'
  const s = Math.round((new Date(iso).getTime() - now) / 1000)
  if (s <= 5) return 'due now'
  if (s < 60) return `in ${s} s`
  if (s < 3600) return `in ${Math.round(s / 60)} min`
  if (s < 86400 * 2) return `in ${Math.round(s / 3600)} h`
  return `in ${Math.round(s / 86400)} d`
}

/** An instant shown as wall time in a time zone: `Mon 30 Nov 09:00`. */
export function inZone(iso: string, tz: string): string {
  try {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: tz, weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false,
    }).format(new Date(iso)).replace(',', '')
  } catch {
    return iso
  }
}

export function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}
