import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { WorkspaceTools } from './WorkspaceTools';
import { setHubMode } from '@/lib/hubMode';
vi.mock('@/context/AuthContext',()=>({useAuth:()=>({user:{username:'tester'}})}));
vi.mock('@/context/AuthContext.lib', ()=>({useAuth:()=>({user:{username:'tester'}})}));
let container:HTMLDivElement;let root:ReturnType<typeof createRoot>;
beforeEach(()=>{vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);localStorage.clear();window.location.hash='';vi.spyOn(window,'scrollTo').mockImplementation(()=>{});container=document.createElement('div');document.body.append(container);root=createRoot(container);});
afterEach(()=>{act(()=>root.unmount());container.remove();vi.restoreAllMocks();vi.unstubAllGlobals();});
it('pins and restores a workspace across modes without navigating away from the app',()=>{
  act(()=>root.render(<WorkspaceTools onCommand={()=>{}} onHelp={()=>{}} onSidebar={()=>{}}/>));
  act(()=>{(container.querySelector('[title="Pin this workspace"]') as HTMLButtonElement).click();});
  expect(container.querySelector('[aria-label="Pinned workspaces"]')?.textContent).toContain('Macro');
  act(()=>setHubMode('pe'));
  const select=container.querySelector('[aria-label="Pinned workspaces"]') as HTMLSelectElement;
  act(()=>{select.value=select.options[1].value;select.dispatchEvent(new Event('change',{bubbles:true}));});
  expect(localStorage.getItem('hub_mode')).toBe('macro');
});
it('applies shared readable-table preferences and reports offline status',()=>{
  act(()=>root.render(<WorkspaceTools onCommand={()=>{}} onHelp={()=>{}} onSidebar={()=>{}}/>));
  const labels=Array.from(container.querySelectorAll('label'));
  act(()=>{(labels.find(x=>x.textContent?.includes('Readable tables'))?.querySelector('input') as HTMLInputElement).click();});
  expect(document.documentElement.classList.contains('terminal-readable')).toBe(true);
  vi.spyOn(navigator,'onLine','get').mockReturnValue(false);
  act(()=>window.dispatchEvent(new Event('offline')));
  expect(container.textContent).toContain('You’re offline');
});

it('survives valid JSON with an invalid saved-workspace shape',()=>{
  localStorage.setItem('terminal.views:tester:main:pins','{"broken":true}');
  localStorage.setItem('terminal.views:tester:main:recent','[null,42]');
  act(()=>root.render(<WorkspaceTools onCommand={()=>{}} onHelp={()=>{}} onSidebar={()=>{}}/>));
  expect(container.textContent).toContain('Pinned (0)');
});

it('exposes the navigation drawer state and activates the shared toggle', () => {
  const toggle = vi.fn();
  const render = (sidebarExpanded: boolean) => act(() => root.render(
    <WorkspaceTools onCommand={() => {}} onHelp={() => {}} onSidebar={toggle} sidebarExpanded={sidebarExpanded} />
  ));
  render(false);
  const button = container.querySelector<HTMLButtonElement>('[aria-controls="terminal-navigation"]')!;
  expect(button.getAttribute('aria-expanded')).toBe('false');
  act(() => button.click());
  expect(toggle).toHaveBeenCalledOnce();
  render(true);
  expect(button.getAttribute('aria-expanded')).toBe('true');
});

it('returns a pinned ML view to its original tab and task', async () => {
  const { setMlTab, setMlTask } = await import('../ml/mlShared');
  act(() => { setHubMode('ml'); setMlTab('visualizer'); setMlTask('recession_12m'); });
  act(() => root.render(<WorkspaceTools onCommand={() => {}} onHelp={() => {}} onSidebar={() => {}} />));
  act(() => container.querySelector<HTMLButtonElement>('[title="Pin this workspace"]')!.click());
  act(() => { setMlTab('overview'); setMlTask('different_task'); setHubMode('trading'); });
  const pins = container.querySelector<HTMLSelectElement>('[aria-label="Pinned workspaces"]')!;
  act(() => { pins.selectedIndex = 1; pins.dispatchEvent(new Event('change', { bubbles: true })); });
  const url = new URL(window.location.href);
  expect(url.searchParams.get('mode')).toBe('ml');
  expect(url.searchParams.get('mltab')).toBe('visualizer');
  expect(url.searchParams.get('task')).toBe('recession_12m');
});
