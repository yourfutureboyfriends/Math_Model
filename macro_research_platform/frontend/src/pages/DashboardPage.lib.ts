import { panelId } from '@/lib/focusMode';
import { PANEL_HELP } from '@/lib/panelHelp';
import { panelLabel } from '@/lib/panels';


// Every panel with an entry in PANEL_HELP gets a "?" in its header (beside the fold chevron).
// Re-applied by the mutation observer, so it survives a panel re-rendering its header.
export function ensureHelpButton(head: HTMLElement, id: string | null) {
  if (!id || !PANEL_HELP[id] || head.querySelector(':scope > [data-help-btn]')) return;
  const b = document.createElement('button');
  b.type = 'button';
  b.dataset.helpBtn = id;
  b.className = 'panel-help-btn';
  b.textContent = '?';
  b.title = 'What is this panel and how do I read it?';
  b.setAttribute('aria-label', 'How to read this panel');
  head.appendChild(b);
}
/** Native buttons make folding usable with Enter/Space, not just a click on the heading. */
export function ensureFoldButton(head: HTMLElement, id: string | null, fold: boolean) {
  if (!id) return;
  let button = head.querySelector<HTMLButtonElement>(':scope > [data-fold-toggle]');
  if (!button) { button = document.createElement('button'); button.type = 'button'; button.dataset.foldToggle = id; button.className = 'workspace-fold-toggle'; head.appendChild(button); }
  button.setAttribute('aria-expanded', String(!fold)); button.setAttribute('aria-label', `${fold ? 'Expand' : 'Collapse'} ${panelLabel(id, id)}`); const text = fold ? '+' : '−'; if (button.textContent !== text) button.textContent = text;
}
/** Fold a top-level panel to its header (the first .section-header): every node off the
 *  path from the panel to its header is hidden while folded. */

export function foldPanel(sec: HTMLElement, fold: boolean) {
  // The panel's own header: the first .section-header, else a card/brief header that leads
  // the panel (a card header further down belongs to a sub-card, not the panel).
  let head = sec.querySelector<HTMLElement>('.section-header');
  if (!head) {
    const alt = sec.querySelector<HTMLElement>('[data-panel-header]');
    let leading = !!alt;
    for (let n = alt; leading && n && n !== sec; n = n.parentElement) leading = n.parentElement?.firstElementChild === n;
    head = leading ? alt : null;
  }
  sec.querySelectorAll<HTMLElement>('[data-fold]').forEach((n) => n.removeAttribute('data-fold'));
  if (!head) { sec.removeAttribute('data-collapsed'); return; }
  head.setAttribute('data-panel-head', '');
  ensureHelpButton(head, panelId(sec));
  ensureFoldButton(head, panelId(sec), fold);
  if (!fold) { sec.removeAttribute('data-collapsed'); return; }
  sec.setAttribute('data-collapsed', '');
  for (let node: HTMLElement = head; node !== sec && node.parentElement; node = node.parentElement) {
    for (const sib of Array.from(node.parentElement.children) as HTMLElement[]) {
      if (sib !== node) sib.setAttribute('data-fold', '');
    }
  }
}
