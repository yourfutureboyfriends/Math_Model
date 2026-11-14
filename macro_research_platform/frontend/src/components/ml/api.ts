/** ML data layer on TanStack Query: cached per key, background refetch, polling while a task trains, retry with
 *  backoff while the server restarts. */
import { QueryClient, useQuery } from '@tanstack/react-query';

export const mlQueryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: 4, retryDelay: (n) => Math.min(8000, 1000 * 2 ** n), refetchOnWindowFocus: false } },
});

export async function get(url: string) {
  const r = await fetch(url);
  const j = await r.json().catch(() => null);
  if (!r.ok) throw new Error(j?.detail ? String(j.detail) : r.status === 404 ? 'The server does not have this endpoint yet — restart the backend' : `HTTP ${r.status}`);
  return j;
}

export function useTasksQ() {
  return useQuery({
    queryKey: ['ml', 'tasks'], queryFn: () => get('/api/v1/ml/tasks').then((j) => j.tasks as any[]),
    refetchInterval: (q) => ((q.state.data as any[] | undefined)?.some((t) => !t.ready || t.training || t.queued) ? 10_000 : 120_000),
  });
}

export function useTaskQ(name: string, enabled = true) {
  return useQuery({
    enabled, queryKey: ['ml', 'task', name], queryFn: () => get(`/api/v1/ml/tasks/${name}`),
    // no result yet and a fit running: poll briskly; a served result with a refit in progress: poll gently until it publishes
    refetchInterval: (q) => { const d = q.state.data as any; return d?.training ? 4_000 : ['queued', 'running'].includes(d?.fit?.state) ? 15_000 : false; },
  });
}

export function useHistoryQ(name: string, enabled: boolean) {
  return useQuery({ queryKey: ['ml', 'history', name], queryFn: () => get(`/api/v1/ml/tasks/${name}/history`), enabled, retry: 2 });
}

/** The task's monthly input history (for replaying the network through time); loaded once per task. */
export function useInputsQ(name: string, enabled: boolean) {
  return useQuery({ queryKey: ['ml', 'inputs', name], queryFn: () => get(`/api/v1/ml/tasks/${name}/inputs`), enabled, staleTime: 6 * 3600_000, retry: 2 });
}

export const useRegistryQ = () => useQuery({ queryKey: ['ml', 'registry'], queryFn: () => get('/api/v1/ml/registry'), refetchInterval: 60_000 });
export const useFeaturesQ = () => useQuery({ queryKey: ['ml', 'features'], queryFn: () => get('/api/v1/ml/features'), staleTime: 10 * 60_000 });
export const useKnowledgeQ = () => useQuery({ queryKey: ['ml', 'knowledge'], queryFn: () => get('/api/v1/ml/knowledge') });

export async function send(url: string, method: 'POST' | 'DELETE', body?: unknown) {
  const r = await fetch(url, body === undefined ? { method } : {
    method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j?.detail ?? `HTTP ${r.status}`);
  await mlQueryClient.invalidateQueries({ queryKey: ['ml'] });
  return j;
}


export function useVisualizerQ(name:string) {
 return useQuery({queryKey:['ml','visualizer',name],queryFn:()=>get(`/api/v1/ml/tasks/${name}/visualizer`),refetchInterval:q=>(q.state.data as any)?.training?2000:60000});
}
export const useDeepStatusQ=()=>useQuery({queryKey:['ml','deep-status'],queryFn:()=>get('/api/v1/ml/deep/status'),refetchInterval:10000});

/** `live` stops the poll while the pushed stream is delivering this panel's frames. */
export function useLiveStateQ(live=false){return useQuery({queryKey:['ml','live-state'],queryFn:()=>get('/api/v1/ml/deep/live'),refetchInterval:live?false:2000});}
export async function refreshLiveState(){
 const response=await fetch('/api/v1/ml/deep/live/refresh',{method:'POST'});
 if(!response.ok)throw new Error('Could not refresh measured network state');
 return response.json();
}

/** `live` stops the poll while the pushed stream is delivering this panel's frames. */
export const useOnlineStatusQ=(live=false)=>useQuery({queryKey:['ml','online-status'],queryFn:()=>get('/api/v1/ml/online/status'),refetchInterval:live?false:30000});

/** `live` stops the poll while the pushed stream is delivering this panel's frames. */
export const useResearchGraphQ=(live=false)=>useQuery({queryKey:['ml','research-graph'],queryFn:()=>get('/api/v1/ml/research/graph'),refetchInterval:live?false:30000});

/** `live` stops the poll while the pushed stream is delivering this panel's frames. */
export const useAutonomousStatusQ=(live=false)=>useQuery({queryKey:['ml','autonomous-status'],queryFn:()=>get('/api/v1/ml/autonomous/status'),refetchInterval:live?false:5000});

export const useFactorDiscoveryQ=()=>useQuery({queryKey:['ml','factor-discovery'],queryFn:()=>get('/api/v1/ml/factor-discovery'),refetchInterval:15000});

export const useLifecycleQ=()=>useQuery({queryKey:['ml','lifecycle'],queryFn:()=>get('/api/v1/ml/lifecycle'),refetchInterval:30000});

// ── Durable jobs, data contracts, experiments, forecasts and serving (api/routers/ml_platform.py) ──
/** Polls fast only while a job is queued or running, so an idle page does not hammer the API. */
export const useJobsQ=()=>useQuery({queryKey:['ml','jobs'],queryFn:()=>get('/api/v1/ml/jobs?limit=60'),
 refetchInterval:q=>((q.state.data as any)?.jobs?.some((j:any)=>j.state==='queued'||j.state==='running')?2000:15000)});
export const useJobQ=(id:string|null)=>useQuery({enabled:!!id,queryKey:['ml','job',id],queryFn:()=>get(`/api/v1/ml/jobs/${id}`),
 refetchInterval:q=>(['queued','running'].includes((q.state.data as any)?.state)?2000:false)});
export const useJobLogQ=(id:string|null)=>useQuery({enabled:!!id,queryKey:['ml','job-log',id],queryFn:()=>get(`/api/v1/ml/jobs/${id}/log?lines=120`),refetchInterval:5000});
export const useOpsHealthQ=()=>useQuery({queryKey:['ml','ops-health'],queryFn:()=>get('/api/v1/ml/ops/health'),refetchInterval:15000});
export const useCatalogueQ=()=>useQuery({queryKey:['ml','catalogue'],queryFn:()=>get('/api/v1/ml/data/catalogue'),staleTime:60_000});
export const useTargetsQ=()=>useQuery({queryKey:['ml','targets'],queryFn:()=>get('/api/v1/ml/data/targets'),staleTime:10*60_000});
export const useExperimentsQ=()=>useQuery({queryKey:['ml','experiments'],queryFn:()=>get('/api/v1/ml/experiments?limit=30'),refetchInterval:30000});
export const useExperimentQ=(id:string|null)=>useQuery({enabled:!!id,queryKey:['ml','experiment',id],queryFn:()=>get(`/api/v1/ml/experiments/${id}`)});
export const useForecastsQ=()=>useQuery({queryKey:['ml','forecasts'],queryFn:()=>get('/api/v1/ml/forecasts'),refetchInterval:60000});
export const useHypothesesQ=()=>useQuery({queryKey:['ml','hypotheses'],queryFn:()=>get('/api/v1/ml/research/hypotheses'),staleTime:60_000});
export const useServingQ=()=>useQuery({queryKey:['ml','serving'],queryFn:()=>get('/api/v1/ml/serving'),refetchInterval:30000});
export const useStorageQ=()=>useQuery({queryKey:['ml','storage'],queryFn:()=>get('/api/v1/ml/artifacts/storage'),staleTime:60_000});

// ── Candidate decisions, revisions, campaigns, retraining, comparisons, policy ──
export const useCandidatesQ=()=>useQuery({queryKey:['ml','candidates'],queryFn:()=>get('/api/v1/ml/candidates'),staleTime:60_000});
export const useCandidateReportQ=(id:string|null)=>useQuery({enabled:!!id,queryKey:['ml','candidate',id],queryFn:()=>get(`/api/v1/ml/candidates/${id}`)});
export const usePeriodsQ=(series:string|null)=>useQuery({enabled:!!series,queryKey:['ml','periods',series],queryFn:()=>get(`/api/v1/ml/data/periods?series=${encodeURIComponent(series??'')}`)});
export const useRevisionsQ=(series:string|null,period:string|null,cutoff:string|null)=>useQuery({enabled:!!series&&!!period,queryKey:['ml','revisions',series,period,cutoff],
 queryFn:()=>get(`/api/v1/ml/data/revisions?series=${encodeURIComponent(series??'')}&period=${period}${cutoff?`&cutoff=${encodeURIComponent(cutoff)}`:''}`)});
export const useCampaignsQ=()=>useQuery({queryKey:['ml','campaigns'],queryFn:()=>get('/api/v1/ml/campaigns'),refetchInterval:60_000});
export const useRetrainingQ=()=>useQuery({queryKey:['ml','retraining'],queryFn:()=>get('/api/v1/ml/retraining'),refetchInterval:30_000});
export const useComparisonsQ=()=>useQuery({queryKey:['ml','comparisons'],queryFn:()=>get('/api/v1/ml/comparisons'),refetchInterval:30_000});
export const usePolicyQ=()=>useQuery({queryKey:['ml','policy'],queryFn:()=>get('/api/v1/ml/promotion-policy'),staleTime:10*60_000});
export const useCampaignQ=(id:string|null)=>useQuery({enabled:!!id,queryKey:['ml','campaign',id],queryFn:()=>get(`/api/v1/ml/campaigns/${id}`),
 refetchInterval:q=>((q.state.data as any)?.state==='evaluating'?3000:30_000)});
export const useMaturityQ=()=>useQuery({queryKey:['ml','maturity'],queryFn:()=>get('/api/v1/ml/maturity'),refetchInterval:60_000});
export const useEfficiencyQ=()=>useQuery({queryKey:['ml','efficiency'],queryFn:()=>get('/api/v1/ml/efficiency'),staleTime:60_000});
export const useOpsStatusQ=()=>useQuery({queryKey:['ml','ops-status'],queryFn:()=>get('/api/v1/ml/ops/status'),refetchInterval:30_000});
export const useSchedulesQ=()=>useQuery({queryKey:['ml','ops-schedules'],queryFn:()=>get('/api/v1/ml/ops/schedules'),refetchInterval:60_000});
export const useIncidentsQ=()=>useQuery({queryKey:['ml','ops-incidents'],queryFn:()=>get('/api/v1/ml/ops/incidents'),refetchInterval:60_000});
export const useOpsSummaryQ=(enabled:boolean)=>useQuery({queryKey:['ops','summary'],queryFn:()=>get('/api/v1/ops/summary?limit=96'),enabled,staleTime:60_000});
export const useReliabilityQ=()=>useQuery({queryKey:['ml','ops-reliability'],queryFn:()=>get('/api/v1/ml/ops/reliability'),staleTime:5*60_000});
export const useReadinessQ=()=>useQuery({queryKey:['ml','readiness'],queryFn:()=>get('/api/v1/ml/data/readiness'),staleTime:5*60_000});
export const useBackupsQ=()=>useQuery({queryKey:['ml','backups'],queryFn:()=>get('/api/v1/ml/backups'),staleTime:5*60_000});
