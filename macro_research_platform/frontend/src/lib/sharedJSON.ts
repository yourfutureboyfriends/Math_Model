import { currentFund } from './fund';
import { fetchJSONWithDeadline } from './fetchDeadline';

type Result = Awaited<ReturnType<typeof fetchJSONWithDeadline>>;
type Entry = { promise: Promise<Result>; controller: AbortController; users: number; completed: number; };
const requests = new Map<string, Entry>();
const counters = { network: 0, shared: 0, cached: 0 };
function scope() {
  try { return currentFund() + ':' + (sessionStorage.getItem('macro_session') ?? 'anonymous'); }
  catch { return currentFund() + ':anonymous'; }
}
export function invalidateSharedJSON() { requests.clear(); }
export function sharedRequestStats() {
  return { ...counters, entries: requests.size, inflight: [...requests.values()].filter(e => !e.completed).length,
    cacheMilliseconds: 2500, note: 'Browser counters since this page loaded; cache is separated by fund and authenticated session.' };
}
/** Subscribers cancel independently. Never reuse a response across a fund/session boundary. */
export function sharedJSON(url: string, parent: AbortSignal, force = false): Promise<Result> {
  if (parent.aborted) return Promise.reject(new DOMException('Request cancelled', 'AbortError'));
  const key = scope() + ':' + url;
  let entry = requests.get(key);
  if (entry?.completed && (force || Date.now() - entry.completed > 2500)) {
    requests.delete(key); entry = undefined;
  }
  if (!entry) {
    for (const [oldKey, old] of requests) if (old.completed && Date.now() - old.completed > 2500) requests.delete(oldKey);
    const controller = new AbortController();
    const next: Entry = { controller, users: 0, completed: 0, promise: Promise.resolve(null as unknown as Result) };
    counters.network++;
    next.promise = fetchJSONWithDeadline(url, controller.signal).then(result => {
      next.completed = Date.now();
      if (!result.response.ok || result.invalid) { if (requests.get(key) === next) requests.delete(key); }
      return result;
    }, error => { if (requests.get(key) === next) requests.delete(key); throw error; });
    requests.set(key, next); entry = next;
  } else if (entry.completed) counters.cached++;
  else counters.shared++;
  const selected = entry; selected.users++;
  return new Promise<Result>((resolve, reject) => {
    let settled = false;
    const finish = () => {
      if (settled) return false;
      settled = true; selected.users--; parent.removeEventListener('abort', cancel);
      if (!selected.users && !selected.completed) {
        // A cancelled request must not be reused by a StrictMode remount.
        if (requests.get(key) === selected) requests.delete(key);
        selected.controller.abort();
      }
      return true;
    };
    const cancel = () => { if (finish()) reject(new DOMException('Request cancelled', 'AbortError')); };
    parent.addEventListener('abort', cancel, { once: true });
    selected.promise.then(value => { if (finish()) resolve(value); }, error => { if (finish()) reject(error); });
  });
}
