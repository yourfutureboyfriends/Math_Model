// Reading a caught value safely: `catch (e)` gives `unknown`, and code only ever wants its message.

/** The message of whatever was thrown: an Error's message, a thrown string, or an object's `message`; '' otherwise
 *  (so `errorMessage(e) || 'fallback'` behaves as `e?.message || 'fallback'` did). */
export const errorMessage = (e: unknown): string => {
  if (e instanceof Error) return e.message;
  if (typeof e === 'string') return e;
  if (e && typeof e === 'object' && 'message' in e && typeof (e as { message: unknown }).message === 'string') return (e as { message: string }).message;
  return '';
};

/** True for an aborted fetch (AbortController / timeout). */
export const isAbort = (e: unknown): boolean => e instanceof DOMException ? e.name === 'AbortError' : (e as { name?: unknown } | null)?.name === 'AbortError';
