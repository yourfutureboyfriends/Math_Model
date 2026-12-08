/**
 * The ML workbench's two summary surfaces, both read from /api/v1/ml/tasks:
 *  - SignalBoard: one card per task on the overview — served probability, a gauge with the base rate and the
 *    shallow networks' range, the serving model and its out-of-sample skill; tasks being fitted say so.
 *  - TaskHero: the selected task's served signal as a header strip on the per-task tabs.
 */
import { useMemo } from 'react';
import type { EChartsCoreOption } from 'echarts/core';
import { EChart, type ECharts } from '@/components/charts/EChart';
import { alpha, axisStyle, useChartTheme } from '@/components/charts/EChart.lib';
import { AnimatedText } from './ui/AnimatedText';
import { fixedDp, pct } from '@/lib/format';
import { Hint } from './ui/Controls';
import { KNOWN_TASKS, setMlTab, setMlTask, skillText, useMlTask } from './mlShared';
import type { MlTaskRow } from '@/types/ml';
import { fitStateText } from './SignalBoard.lib';

const MODEL_LABEL: Record<string, string> = {
  champion: 'Logistic', network: 'Neural net', factor_logit: 'Factor', factor_network: 'Factor NN', forest: 'Forest', boosting: 'Boosting',
  regime_switch: 'Regime', deep_sequence: 'Deep GRU', sections: 'Sections', autonomous_tft: 'Autonomous TFT', average: 'Average', top5: 'Best five',
};
const modelLabel = (m?: string | null) => (m ? MODEL_LABEL[m] ?? m : '—');
const clamp = (v: number) => Math.max(0, Math.min(100, v * 100));
const tone = (v: number | null | undefined) => (v === null || v === undefined ? '' : v > 0 ? 'text-green' : v < 0 ? 'text-red' : '');

/** Probability gauge: fill = served probability, band = the networks' range, tick = the base rate. */
export function Gauge({ p, range, base }: { p: number; range?: [number, number] | null; base?: number | null }) {
  return (
    <div>
      <div className="ml-gauge" role="img" aria-label={`Probability ${pct(p)}${base !== null && base !== undefined ? `, base rate ${pct(base)}` : ''}`}>
        {range && <span className="ml-gauge-range" style={{ left: `${clamp(range[0])}%`, width: `${Math.max(0.8, clamp(range[1]) - clamp(range[0]))}%` }} />}
        <span className="ml-gauge-fill" style={{ width: `${clamp(p)}%` }} />
        {base !== null && base !== undefined && <span className="ml-gauge-base" style={{ left: `calc(${clamp(base)}% - 1px)` }} title={`Base rate ${pct(base)}`} />}
      </div>
      <div className="ml-gauge-scale mt-1"><span>0%</span><span>{base !== null && base !== undefined ? `base ${pct(base)}` : ''}</span><span>100%</span></div>
    </div>
  );
}


function Busy({ t }: { t: MlTaskRow }) {
  const { state, text } = fitStateText(t);
  return <><div className="ml-card-busy" data-state={state} role="status">{text}</div>{t.training && <span className="ml-card-bar" aria-hidden />}</>;
}

/** The desk's headline figure this task challenges — shown beside the served probability so the two aren't read as a conflict. */
function HeadlineNote({ h }: { h: { label: string; probability: number; model: string; relation: string } }) {
  return (
    <Hint text={`${h.model}. ${h.relation}`}>
      <div className="mt-1 text-[11px] text-text-tertiary">{h.label} <span className="font-mono text-text-secondary">{pct(h.probability)}</span> · this is a challenger</div>
    </Hint>
  );
}

export function SignalBoard({ tasks }: { tasks: MlTaskRow[] | undefined }) {
  const sel = useMlTask();
  const theme = useChartTheme();
  const rows: MlTaskRow[] = tasks?.length ? tasks : KNOWN_TASKS.map((k) => ({ ...k, ready: false }));
  const readyRows = useMemo(() => rows.filter((r) => r.ready && r.signal), [rows]);

  const overviewOption = useMemo<EChartsCoreOption | null>(() => {
    if (readyRows.length < 2) return null;
    const ax = axisStyle(theme);
    return {
      grid: { left: 8, right: 24, top: 28, bottom: 20, containLabel: true },
      toolbox: { show: false },
      legend: { show: true, top: 0, left: 0 },
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${v}%` },
      xAxis: { ...ax, type: 'value', min: 0, max: 100, axisLabel: { formatter: '{value}%', color: theme.mutedText, fontSize: 10 } },
      yAxis: {
        ...ax,
        type: 'category',
        inverse: true,
        data: readyRows.map((r) => (r.title.length > 26 ? `${r.title.slice(0, 25)}…` : r.title)),
        axisLine: { show: false },
        splitLine: { show: false },
      },
      series: [
        {
          name: 'Base Rate',
          type: 'bar',
          barMaxWidth: 9,
          itemStyle: { color: alpha(theme.mutedText, 0.45), borderRadius: [0, 3, 3, 0] },
          data: readyRows.map((r) => Number(fixedDp((r.base_rate ?? 0) * 100, 1))),
        },
        {
          name: 'Served Prob',
          type: 'bar',
          barMaxWidth: 9,
          data: readyRows.map((r) => {
            const sk = r.signal?.skill_vs_base_rate ?? 0;
            return {
              value: Number(fixedDp((r.signal?.probability ?? 0) * 100, 1)),
              taskId: r.task,
              itemStyle: {
                borderRadius: [0, 3, 3, 0],
                color: sk > 0 ? theme.series[0] : sk < 0 ? theme.amber : theme.accent,
              },
            };
          }),
        },
      ],
    };
  }, [readyRows, theme]);

  const handleReady = (chart: ECharts) => {
    chart.off('click');
    chart.on('click', (p: unknown) => {
      const id = (p as { data?: { taskId?: string } })?.data?.taskId;
      if (id) {
        setMlTask(id);
        setMlTab('lab');
      }
    });
  };

  return (
    <div className="space-y-3">
      {overviewOption && (
        <div className="rounded-xl border border-border bg-surface-1 p-3">
          <div className="mb-1 flex items-center justify-between">
            <span className="text-2xs font-semibold uppercase tracking-wider text-text-secondary">
              Served Probability vs Historical Base Rate ({readyRows.length} active tasks)
            </span>
            <span className="text-[10px] text-text-tertiary">Click any bar to inspect in Model Lab</span>
          </div>
          <EChart
            height={Math.max(150, readyRows.length * 26 + 44)}
            option={overviewOption}
            onReady={handleReady}
            ariaLabel="ML served probability versus base rate comparison"
          />
        </div>
      )}
      <div className="ml-board" aria-label="Served signal per task">
        {rows.map((t) => {
          const s = t.signal;
          const open = () => { setMlTask(t.task); setMlTab('lab'); };
          return (
            <button key={t.task} type="button" className="ml-card" data-selected={sel === t.task} onClick={open} title={t.question ?? undefined}>
              <div className="ml-card-title">{t.title}</div>
              {t.ready && s ? <>
                <div className="flex items-end justify-between gap-2">
                  <span className="ml-card-value"><AnimatedText value={pct(s.probability)} /></span>
                  <span className={`font-mono text-[11px] ${tone(s.skill_vs_base_rate)}`}>skill {skillText(s.skill_vs_base_rate)}</span>
                </div>
                <Gauge p={s.probability} range={t.network_range} base={t.base_rate} />
                {t.headline && <HeadlineNote h={t.headline} />}
                <div className="ml-card-meta">
                  {s.model === 'autonomous_tft'
                    ? <Hint text="Promoted by automated evidence gates without a PM or risk approval"><span className="ml-pill" data-tone="warn">{modelLabel(s.model)} · no sign-off</span></Hint>
                    : <span className="ml-pill" data-tone="prod">{modelLabel(s.model)}</span>}
                  {t.flags?.length ? <span className="ml-pill" data-tone="warn">⚠ {t.flags.length} data</span> : <span className="ml-pill" data-tone="ok">data ✓</span>}
                  {t.as_of && <span className="ml-auto font-mono">{t.as_of}</span>}
                </div>
              </> : <Busy t={t} />}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function TaskHero({ tasks }: { tasks: MlTaskRow[] | undefined }) {
  const sel = useMlTask();
  const t: MlTaskRow | undefined = tasks?.find((x) => x.task === sel) ?? KNOWN_TASKS.find((x) => x.task === sel);
  if (!t) return null;
  const s = t.ready ? t.signal : null;
  return (
    <section className="ml-hero" aria-label="Selected task">
      <div className="min-w-0">
        <div className="text-[10px] uppercase tracking-[.1em] text-text-tertiary">Selected task</div>
        <div className="text-[15px] font-semibold text-text-primary">{t.title}</div>
        {t.question && <div className="ml-hero-q">{t.question}</div>}
        {s && <div className="mt-2 max-w-[420px]"><Gauge p={s.probability} range={t.network_range} base={t.base_rate} /></div>}
      </div>
      {s ? (
        <div className="ml-hero-figs">
          <div className="ml-hero-fig"><b><AnimatedText value={pct(s.probability)} /></b><span>served</span></div>
          <div className="ml-hero-fig"><b className={tone(s.skill_vs_base_rate)}>{skillText(s.skill_vs_base_rate)}</b><span>skill vs base</span></div>
          <div className="ml-hero-fig"><b className="text-[15px]">{modelLabel(s.model)}</b><span>{s.model === 'autonomous_tft' ? 'no sign-off' : 'serving'}</span></div>
          {t.as_of && <div className="ml-hero-fig"><b className="text-[15px]">{t.as_of}</b><span>inputs as of</span></div>}
          {t.state === 'stale' && <div className="ml-hero-fig" role="status"><b className="text-[15px] text-amber">{t.month}</b><span>stale fit · {t.training ? 'refit running' : t.queued ? 'refit queued' : 'refit pending'}</span></div>}
          {t.state === 'fresh' && (t.training || t.queued) && <div className="ml-hero-fig" role="status"><b className="text-[15px]">{t.training ? 'running' : 'queued'}</b><span>refit · current result still served</span></div>}
          {t.headline && (
            <Hint text={`${t.headline.model}. ${t.headline.relation}`}>
              <div className="ml-hero-fig"><b>{pct(t.headline.probability)}</b><span>dashboard headline</span></div>
            </Hint>)}
        </div>
      ) : <div className="ml-card-busy" data-state={fitStateText(t).state} role="status">{fitStateText(t).text}</div>}
    </section>
  );
}
