// Keeping live pop-ups (LivePopups.tsx) from covering what you are working on.

export interface Box { left: number; top: number; right: number; bottom: number }

/** Do two boxes overlap, allowing `margin` px of breathing room? */
export function overlaps(a: Box, b: Box, margin = 8): boolean {
  return a.left < b.right + margin && a.right > b.left - margin && a.top < b.bottom + margin && a.bottom > b.top - margin;
}

/** Is this element somewhere you type (a text box, text area, select or editable region)? */
export function isEditable(el: Element | null): boolean {
  if (!el) return false;
  const tag = el.tagName;
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (tag === 'INPUT') return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range', 'color', 'file', 'image'].includes((el as HTMLInputElement).type);
  return (el as HTMLElement).isContentEditable === true;
}
