/** Ask the panel holding element `id` (or every panel, with '*') to mount now — the sidebar does this before it
 *  scrolls to a panel whose anchor lives inside the panel's own component. */

export function revealNear(id: string) { window.dispatchEvent(new CustomEvent('whennear:reveal', { detail: id })); }
