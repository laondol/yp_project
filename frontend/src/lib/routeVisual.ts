// 경로 구간/환승 표시용 시각 규칙
import type { RouteChain, RouteLeg, RouteOption } from './routeChain'

export type LegKind = 'walk' | 'bike' | 'bus' | 'subway' | 'train' | 'taxi' | 'etc'

export function legKind(mode?: string): LegKind {
  const m = String(mode || '')
  if (m.includes('도보') || m.includes('🚶')) return 'walk'
  if (m.includes('자전거') || m.includes('🚲')) return 'bike'
  if (m.includes('버스') || m.includes('🚌')) return 'bus'
  if (m.includes('지하철') || m.includes('전철') || m.includes('🚇') || m.includes('🚄')) return 'subway'
  if (m.includes('기차') || m.includes('열차') || m.includes('🚆')) return 'train'
  if (m.includes('택시') || m.includes('🚕')) return 'taxi'
  return 'etc'
}

// 수도권 노선 색
const LINE_COLORS: Array<[RegExp, string]> = [
  [/1호선/, '#0052A4'],
  [/2호선/, '#00A84D'],
  [/3호선/, '#EF7C1C'],
  [/4호선/, '#00A5DE'],
  [/5호선/, '#996CAC'],
  [/6호선/, '#CD7C2F'],
  [/7호선/, '#747F00'],
  [/8호선/, '#E6186C'],
  [/9호선/, '#BDB092'],
  [/경의중앙/, '#77C4A3'],
  [/경춘/, '#0C8E72'],
  [/수인분당|분당/, '#F5A200'],
  [/신분당/, '#D4003B'],
  [/경강/, '#0054A6'],
  [/서해/, '#8FC31F'],
  [/공항철도|공항/, '#0090D2'],
  [/인천1/, '#7CA8D5'],
  [/인천2/, '#ED8B00'],
  [/의정부/, '#FDA600'],
  [/에버/, '#56AD2D'],
  [/우이신설/, '#B7C452'],
  [/김포골드/, '#A17800'],
  [/신림/, '#6789CA'],
  [/GTX-?A/, '#9A6292'],
]

export function lineColor(name?: string): string {
  const s = String(name || '')
  for (const [re, c] of LINE_COLORS) if (re.test(s)) return c
  return '#0d6efd'
}

export function lineName(leg: RouteLeg): string {
  return String(leg.subway_name || leg.detail || '').replace(/\(.*?\)/g, '').trim()
}

// 구간 카드 배경/테두리
export interface SegStyle {
  bar: string
  bg: string
  border: string
  chip: string
  chipText: string
}

export function segStyle(leg: RouteLeg): SegStyle {
  const k = legKind(leg.mode)
  if (k === 'bus') {
    return { bar: '#198754', bg: '#f0fbf4', border: '#b7e4c7', chip: '#198754', chipText: '#fff' }
  }
  if (k === 'subway' || k === 'train') {
    const c = k === 'train' ? '#0d6efd' : lineColor(lineName(leg))
    return { bar: c, bg: `${c}14`, border: `${c}55`, chip: c, chipText: '#fff' }
  }
  if (k === 'taxi') {
    return { bar: '#f0ad00', bg: '#fff9e6', border: '#ffe08a', chip: '#f0ad00', chipText: '#212529' }
  }
  if (k === 'bike') {
    return { bar: '#0dcaf0', bg: '#effbfe', border: '#a5e9f7', chip: '#0aa2c0', chipText: '#fff' }
  }
  if (k === 'walk') {
    return { bar: '#adb5bd', bg: '#f8f9fa', border: '#dee2e6', chip: '#6c757d', chipText: '#fff' }
  }
  return { bar: '#6c757d', bg: '#fff', border: '#dee2e6', chip: '#6c757d', chipText: '#fff' }
}

/** 환승: 대중교통 구간 사이의 도보/자전거 이동 */
export function isTransferAt(legs: RouteLeg[], i: number): boolean {
  const k = legKind(legs[i]?.mode)
  if (k !== 'walk' && k !== 'bike') return false
  const prev = i > 0 ? legKind(legs[i - 1]?.mode) : 'etc'
  const next = i < legs.length - 1 ? legKind(legs[i + 1]?.mode) : 'etc'
  const transit = (x: LegKind) => x === 'bus' || x === 'subway' || x === 'train'
  return transit(prev) && transit(next)
}

/** 출구번호 (예: '3번 출구' → '3') */
export function exitNo(leg: RouteLeg): string {
  const s = `${leg.detail || ''} ${leg.to || ''} ${leg.from || ''}`
  const m = s.match(/(\d+)\s*번\s*출구/)
  return m ? m[1] : ''
}

export function chainHasTransfer(chain: RouteChain | null): boolean {
  if (!chain) return false
  return chain.legs.some((_, i) => isTransferAt(chain.legs, i))
}

const OPTION_COLORS = ['#0d6efd', '#198754', '#fd7e14', '#6f42c1', '#20c997', '#dc3545', '#0dcaf0', '#e83e8c']

export function optionColor(i: number): string {
  return OPTION_COLORS[i % OPTION_COLORS.length]
}

/** 택시는 항상 마지막 */
export function taxiLast(options: RouteOption[]): RouteOption[] {
  const isTaxi = (o: RouteOption) => legKind((o.steps || [])[0]?.mode) === 'taxi' || String(o.source || '') === 'taxi'
  return [...options].sort((a, b) => Number(isTaxi(a)) - Number(isTaxi(b)))
}
