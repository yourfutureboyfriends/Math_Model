import { afterEach, beforeEach, expect, it } from 'vitest';
import { getHubMode, modeUrl, setHubMode } from './hubMode';
import { urlSticky } from './urlState';

beforeEach(() => { localStorage.clear(); history.replaceState(null, '', '/'); });
afterEach(() => { localStorage.clear(); history.replaceState(null, '', '/'); });

it('puts the workspace in the address, adds a history entry per switch and keeps Markets hashes only in Markets', () => {
  setHubMode('macro');
  expect(window.location.search).toBe('?mode=macro');
  const before = history.length;
  setHubMode('pe');
  expect(window.location.search).toBe('?mode=pe');
  expect(history.length).toBe(before + 1);                      // Back returns to Macro
  expect(modeUrl('ml', { pathname: '/', search: '?mode=markets&x=1', hash: '#mkt/HP' })).toBe('/?mode=ml&x=1');
  expect(modeUrl('markets', { pathname: '/', search: '?mode=ml', hash: '#mkt/HP' })).toBe('/?mode=markets#mkt/HP');
});

it('reads the workspace from the address before the remembered one, and old research links as Macro', () => {
  localStorage.setItem('hub_mode', 'pe');
  history.replaceState(null, '', '/?mode=ml');
  expect(getHubMode()).toBe('ml');
  history.replaceState(null, '', '/?mode=research');
  expect(getHubMode()).toBe('macro');
  history.replaceState(null, '', '/?mode=nonsense');
  expect(getHubMode()).toBe('pe');
});

it('keeps a tab in the address, ignores invalid values and falls back to the remembered choice', () => {
  const tab = urlSticky<'a' | 'b'>('t', 'k', 'evt-t', (v): v is 'a' | 'b' => v === 'a' || v === 'b', 'a');
  expect(tab.get()).toBe('a');
  tab.set('b');
  expect(new URLSearchParams(window.location.search).get('t')).toBe('b');
  expect(localStorage.getItem('k')).toBe('b');
  history.replaceState(null, '', '/?t=zzz');
  expect(tab.get()).toBe('b');                                  // invalid address value → remembered choice
  history.replaceState(null, '', '/?t=a');
  expect(tab.get()).toBe('a');                                  // a link wins over the remembered choice
});

it('adds a history entry for the first real tab change, so Back returns to the tab shown before', () => {
  localStorage.setItem('k2', 'a');
  const tab = urlSticky<'a' | 'b'>('t2', 'k2', 'evt-t2', (v): v is 'a' | 'b' => v === 'a' || v === 'b', 'a');
  const before = history.length;
  tab.set('b');
  expect(history.length).toBe(before + 1);
  tab.set('b');
  expect(history.length).toBe(before + 1);                      // same value: no new entry
});

it('drops another workspace\'s view parameters when switching', () => {
  expect(modeUrl('markets', { pathname: '/', search: '?mode=ml&mltab=candidates&task=oil_up_3m&x=1', hash: '' })).toBe('/?mode=markets&x=1');
  expect(modeUrl('ml', { pathname: '/', search: '?mode=pe&petab=pipeline&mltab=data', hash: '' })).toBe('/?mode=ml&mltab=data');
});
