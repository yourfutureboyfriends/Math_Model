// The ML workbench uses the platform's shared chart engine, with one change: the chart tools (zoom, restore, data,
// save) appear only while the pointer or keyboard focus is on the chart. They are switched on the live instance, so
// hovering never redraws the chart, resets a zoom or replays an animation.
import { type ComponentProps, useMemo, useRef } from 'react';
import { EChart as SharedEChart } from '@/components/charts/EChart';

type Props = ComponentProps<typeof SharedEChart>;
type Instance = Parameters<NonNullable<Props['onReady']>>[0];

export function EChart(props: Props) {
  const inst = useRef<Instance | null>(null);
  const opt = props.option as { toolbox?: { show?: boolean } };
  const optedOut = opt.toolbox?.show === false;
  const option = useMemo(() => (optedOut ? props.option : { ...props.option, toolbox: { ...(opt.toolbox ?? {}), show: false } }),
    [props.option]); // eslint-disable-line react-hooks/exhaustive-deps -- derived from the option alone
  const tools = (show: boolean) => { if (optedOut) return; try { inst.current?.setOption({ toolbox: { show } }, { lazyUpdate: true }); } catch { /* chart mid-update */ } };
  return (
    <div className="ml-chart" onMouseEnter={() => tools(true)} onMouseLeave={() => tools(false)} onFocusCapture={() => tools(true)} onBlurCapture={() => tools(false)}>
      <SharedEChart {...props} option={option} onReady={(c) => { inst.current = c; props.onReady?.(c); }} />
    </div>
  );
}
