import { Bar, BarChart, Cell, LabelList, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Report } from '../api/client'
import { useCompanyName } from '../api/client'

type Chart = Report['charts'][number]
const full = (v: unknown) => Number(v).toLocaleString('en-US')
const text = { fill: 'var(--muted)', fontSize: 12 }
const label = { fill: 'var(--ink)', fontSize: 12 }
const tooltip = {
  contentStyle: { background: 'var(--card)', border: '1px solid var(--line)', borderRadius: 6, color: 'var(--ink)', fontSize: 13 },
  itemStyle: { color: 'var(--ink)' },
  cursor: { fill: 'var(--line)', opacity: 0.35 },
}

/** Revenue is many times larger than cash flow, so each gets its own plot instead of a second axis. */
function Trend({ chart }: { chart: Extract<Chart, { kind: 'trend' }> }) {
  const panels = [['revenue', 'Revenue'], ['operating_cash_flow', 'Operating cash flow']] as const
  return (
    <div className="grid gap-6 sm:grid-cols-2">
      {panels.filter(([key]) => chart.data.some((d) => d[key] !== null)).map(([key, name]) => (
        <figure key={key}>
          <figcaption className="mb-1 text-sm">{name} <span className="text-muted">({chart.unit})</span></figcaption>
          <ResponsiveContainer width="100%" height={190}>
            <BarChart data={chart.data} margin={{ top: 20, right: 8, left: 8, bottom: 0 }}>
              <XAxis dataKey="period" tick={text} tickLine={false} axisLine={false} tickMargin={chart.data.some((d) => Number(d[key]) < 0) ? 18 : 4} height={40} />
              <ReferenceLine y={0} stroke="var(--line)" />
              <Tooltip {...tooltip} formatter={(v) => [`${full(v)} ${chart.unit}`, name]} />
              <Bar dataKey={key} fill="var(--up)" barSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false}>
                <LabelList dataKey={key} position="top" formatter={full} {...label} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </figure>
      ))}
    </div>
  )
}

function Drivers({ chart }: { chart: Extract<Chart, { kind: 'drivers' }> }) {
  const far = Math.max(...chart.data.map((d) => Math.abs(d.effect))) * 1.6
  return (
    <figure>
      <figcaption className="mb-1 text-sm">{chart.title} <span className="text-muted">({chart.unit}, against the year before)</span></figcaption>
      <div className="mb-1 flex gap-4 text-xs text-muted">
        <span><i className="mr-1 inline-block size-2.5 rounded-sm bg-(--down)" />Less cash</span>
        <span><i className="mr-1 inline-block size-2.5 rounded-sm bg-(--up)" />More cash</span>
      </div>
      <ResponsiveContainer width="100%" height={chart.data.length * 38 + 10}>
        <BarChart data={chart.data} layout="vertical" margin={{ top: 0, right: 8, left: 0, bottom: 0 }}>
          <XAxis type="number" hide domain={[-far, far]} />
          <YAxis type="category" dataKey="name" width={170} tick={text} tickLine={false} axisLine={false} />
          <ReferenceLine x={0} stroke="var(--muted)" />
          <Tooltip {...tooltip} formatter={(v) => [`${full(v)} ${chart.unit}`, 'Effect on cash']} />
          <Bar dataKey="effect" barSize={18} radius={[0, 4, 4, 0]} isAnimationActive={false}>
            {chart.data.map((d) => <Cell key={d.name} fill={d.effect < 0 ? 'var(--down)' : 'var(--up)'} />)}
            <LabelList dataKey="effect" position="right" formatter={full} {...label} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </figure>
  )
}

export function Charts({ charts }: { charts: Chart[] }) {
  const companyName = useCompanyName()
  const several = new Set(charts.map((c) => c.company)).size > 1
  return (
    <div className="space-y-8">
      {charts.map((c) => (
        <div key={c.kind + c.company}>
          {several && <h3 className="mb-2 text-sm font-semibold">{companyName(c.company)}</h3>}
          {c.kind === 'trend' ? <Trend chart={c} /> : <Drivers chart={c} />}
        </div>
      ))}
    </div>
  )
}
