import { expect, it } from 'vitest';
import { getHubMode, setHubMode } from './hubMode';
import { navigationFor } from './navigation';
import { revealPanel, workspacePanels } from './focusMode';

it('includes My Desk in the first Macro group only', () => {
  const [first, next] = navigationFor('macro');
  expect(workspacePanels(first.title, [], 'macro').has('my-desk')).toBe(true);
  expect(workspacePanels(next.title, [], 'macro').has('my-desk')).toBe(false);
});

it('opens a Macro panel from Markets even when the saved Macro filter already includes it', () => {
  setHubMode('markets');
  expect(revealPanel('morning-brief')).toBe(true);
  expect(getHubMode()).toBe('macro');
});
