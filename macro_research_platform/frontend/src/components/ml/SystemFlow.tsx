/** Whole-system visualizer: how one task's forecast is made, month by month — inputs, every model, the combinations
 *  and the served forecast (api/ml/system_view.py). */
import { useEffect, useMemo, useRef, useState } from 'react';
import { fixedDp, pct } from '@/lib/format';
import { EChart } from '@/components/ml/ui/EChart';
import { useChartTheme } from '@/components/ml/ui/chartHelpers';
import { Panel, RangeSlider, Segmented } from '@/components/ml/ui/Controls';
import { useMlTask } from '@/components/ml/mlShared';
import { flowOption, frameCount, frameLabel, isNow, membersAt, modelAt, modelOrder, summaryAt, timelineOption, useSystemQ } from './systemFlowLib';

const FLOW_H = 440;
const INPUT_NAMES: Record<string, string> = { core: 'core inputs', panel: 'the data panel', text: 'text & news', factors: 'panel factors', activity: 'the activity composite' };

function usePrefersStill() {
  const [still, setStill] = useState(false);
  useEffect(() => {
    const media = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    const update = () => setStill(!!media?.matches || document.documentElement.classList.contains('terminal-reduce-motion'));
    update();
    media?.addEventListener('change', update);
    return () => media?.removeEventListener('change', update);
  }, []);
  return still;
}

export function SystemFlow() {
  const task = useMlTask();
  const q = useSystemQ(task);
  const s = q.data?.models && Array.isArray(q.data.months) ? q.data : undefined;
  const t = useChartTheme();
  const still = usePrefersStill();
  const [frame, setFrame] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [speed, setSpeed] = useState<'1' | '4' | '12'>('4');
  const [loop, setLoop] = useState(false);
  const n = s ? frameCount(s) : 0;
  const i = frame == null ? n - 1 : Math.min(frame, n - 1);
  useEffect(() => { setFrame(null); setPlaying(false); setSelected(null); }, [task]);
  // One orchestrated moment: the first time a task's system is shown, replay its last three years quickly and settle
  // on now. Never with reduced motion, and only once per task per page visit.
  const introduced = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!s || still || introduced.current.has(task) || n < 40) return;
    introduced.current.add(task);
    setSpeed('12'); setFrame(n - 37); setPlaying(true);
  }, [s, still, task, n]);
  useEffect(() => {
    if (!playing || !s) return;
    const id = window.setInterval(() => setFrame((f) => {
      const next = (f ?? n - 1) + 1;
      if (next >= n) { if (loop) return 0; setPlaying(false); return n - 1; }
      return next;
    }), still ? 400 : Math.max(40, 520 / Number(speed)));
    return () => window.clearInterval(id);
  }, [playing, s, n, still, speed, loop]);
  useEffect(() => { const stop = () => { if (document.visibilityState === 'hidden') setPlaying(false); }; document.addEventListener('visibilitychange', stop); return () => document.removeEventListener('visibilitychange', stop); }, []);
  const [box, setBox] = useState<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(1000);
  useEffect(() => {
    if (!box || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width) || 1000));
    ro.observe(box);
    return () => ro.disconnect();
  }, [box]);
  const flow = useMemo(() => (s ? flowOption(s, i, t, selected, still, { w: width, h: FLOW_H }) : null), [s, i, t, selected, still, width]);
  const timeline = useMemo(() => (s ? timelineOption(s, i, t, selected) : null), [s, i, t, selected]);

  if (q.isError) return <Panel title="How this forecast is made"><p className="text-xs text-amber">{(q.error as Error).message}</p></Panel>;
  if (!s || !flow || !timeline) return <Panel title="How this forecast is made"><p className="text-xs text-text-tertiary">{q.data ? 'The server returned no system view for this task — restart the backend to load it.' : 'Loading every model’s record…'}</p></Panel>;

  const sum = summaryAt(s, i);
  const sel = selected ? s.models[selected] : null;
  const members = membersAt(s, i);
  const start = () => { if (i >= n - 1) setFrame(0); setPlaying((v) => !v); };
  const seek = (v: number) => { setPlaying(false); setFrame(Math.max(0, Math.min(n - 1, v))); };
  return (
    <Panel title="How this forecast is made" sub={<>{s.question} Every model reads its own inputs; the average and the best five combine them; one path is served. Brighter boxes mean higher probability; a dashed border means the model is statistically worse than the best. Click a model to follow its path.</>}>
      <p className="text-sm mb-2" aria-live="polite">
        <b>{sum.label}</b>: served {pct(sum.served)}. The {sum.total} models range from {pct(sum.low)} to {pct(sum.high)}; {sum.above} of {sum.total} are above the base rate of {pct(s.base_rate)}.{' '}
        {sum.outcome === 'unknown' ? (isNow(s, i) ? 'The outcome is not known yet.' : 'The outcome is restricted or not yet known.') : `The answer turned out ${sum.outcome}.`}
      </p>
      <div className="flex flex-wrap items-center gap-2 mb-2 text-xs">
        <button className="ml-btn" onClick={start} aria-pressed={playing}>{playing ? 'Pause' : i >= n - 1 ? 'Replay from 1985' : 'Play'}</button>
        <button className="ml-btn" disabled={i === 0} onClick={() => seek(i - 1)} aria-label="Previous month">Previous</button>
        <button className="ml-btn" disabled={i >= n - 1} onClick={() => seek(i + 1)} aria-label="Next month">Next</button>
        <button className="ml-btn" disabled={i >= n - 1} onClick={() => seek(n - 1)}>Now</button>
        <Segmented label="Playback speed" value={speed} onChange={(v) => setSpeed(v)} options={[{ value: '1', label: '1×' }, { value: '4', label: '4×' }, { value: '12', label: '12×' }]} />
        <label className="inline-flex items-center gap-1.5 cursor-pointer"><input type="checkbox" checked={loop} onChange={(e) => setLoop(e.target.checked)} /> Loop</label>
        <label className="ml-auto">Follow a model{' '}
          <select className="ml-btn" aria-label="Model to follow" value={selected ?? ''} onChange={(e) => setSelected(e.target.value || null)}>
            <option value="">All models</option>
            {modelOrder(s).map((k) => <option key={k} value={k}>{s.models[k].name}</option>)}
          </select>
        </label>
      </div>
      <RangeSlider label="Month" value={i} min={0} max={n - 1} step={1} onChange={seek} />
      <div className="overflow-x-auto" tabIndex={0} role="group" aria-label="Forecast system diagram. Left and right arrows step months; Home and End jump to the first month and now."
        onKeyDown={(e) => { if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) { e.preventDefault(); seek(e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : i + (e.key === 'ArrowLeft' ? -1 : 1)); } }}>
        {/* capped and centred so the links stay readable on very wide screens */}
        <div className="min-w-[560px] max-w-[1280px] mx-auto" ref={setBox}>
          <EChart option={flow} height={FLOW_H} merge ariaLabel={`Forecast system for ${frameLabel(s, i)}`}
            onReady={(c) => { c.off('click'); c.on('click', (p) => { const id = (p as { data?: { id?: string } }).data?.id; if (id?.startsWith('m:')) setSelected((v) => (v === id.slice(2) ? null : id.slice(2))); }); }} />
        </div>
      </div>
      {sel && selected && <div className="border border-border rounded p-3 text-xs mt-2" aria-live="polite">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <b className="text-sm">{sel.name}</b>
          <span>{pct(modelAt(s, selected, i))} in {frameLabel(s, i)}</span>
          <span>Reads {sel.inputs.map((x) => INPUT_NAMES[x] ?? x).join(', ')}</span>
          <span>Skill {sel.skill == null ? '—' : fixedDp(sel.skill, 3)}, AUC {sel.auc ?? '—'}</span>
          <span>{sel.in_mcs == null ? 'Not tested' : sel.in_mcs ? `Tied for best (MCS p ${fixedDp(sel.mcs_p ?? 0, 2)})` : `Statistically worse than the best (MCS p ${fixedDp(sel.mcs_p ?? 0, 3)})`}</span>
          <span>{members.includes(selected) ? 'In this year’s best five' : 'Not in this year’s best five'}</span>
          <button className="ml-btn ml-auto" onClick={() => setSelected(null)}>Show all models</button>
        </div>
      </div>}
      <div className="mt-2">
        <EChart option={timeline} height={200} ariaLabel="Served forecast, combinations and the spread of every model over time"
          onReady={(c) => { c.getZr().off('click'); c.getZr().on('click', (e) => { const pt = [e.offsetX, e.offsetY]; if (!c.containPixel('grid', pt)) return; const x = c.convertFromPixel({ seriesIndex: 0 }, pt) as number[]; if (Array.isArray(x) && Number.isFinite(x[0])) seek(Math.round(x[0])); }); }} />
        <p className="text-[10px] text-text-tertiary">Grey band: the range of all {sum.total} models each month. {(s.base_rate ?? 0) >= 0.3 ? 'Marks along the bottom' : 'Shaded columns'}: months whose answer was yes. Click the chart to jump to a month. {s.basis}</p>
      </div>
    </Panel>
  );
}
