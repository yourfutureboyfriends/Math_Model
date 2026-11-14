/** One line saying the figures shown are the last good answer because a background refresh failed. */
export function StaleNote({ error, updatedAt }: { error: Error | null | undefined; updatedAt: number | null | undefined }) {
  if (!error) return null;
  const when = updatedAt ? new Date(updatedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : 'an earlier load';
  return (
    <div role="status" className="text-2xs text-amber mb-2">
      Stale: showing data from {when}; the latest refresh failed ({error.message}).
    </div>
  );
}
