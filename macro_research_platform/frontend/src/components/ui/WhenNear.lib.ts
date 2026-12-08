/** Ask the panel holding element `id` (or every panel, with '*') to mount now — the sidebar does this before it
 *  scrolls to a panel whose anchor lives inside the panel's own component. */

export function revealNear(id: string) { window.dispatchEvent(new CustomEvent('whennear:reveal', { detail: id })); }

/** Whether a not-yet-mounted placeholder names panel `id` (its WhenNear lists the id): waking it is enough. */
export function hasPlaceholderFor(id: string): boolean {
  if (typeof document === 'undefined') return false;
  return Array.from(document.querySelectorAll<HTMLElement>('[data-near-ids]')).some((el) => (el.dataset.nearIds ?? '').split(' ').includes(id));
}
