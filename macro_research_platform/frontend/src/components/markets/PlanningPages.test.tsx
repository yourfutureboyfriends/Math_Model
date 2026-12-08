import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { ExecutionPlanner, FxCashPlanner, StressLab } from './PlanningPages';
it('renders usable standalone planners without loading external feeds',()=>{
 vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);
 const host=document.createElement('div'),root=createRoot(host);document.body.append(host);
 try{
  act(()=>root.render(<ExecutionPlanner/>));expect(host.textContent).toContain('Estimated trading sessions');expect(host.textContent).toContain('1,020');
  act(()=>root.render(<StressLab/>));expect(host.textContent).toContain('-11,000');
  act(()=>Array.from(host.querySelectorAll('button')).find(b=>b.textContent==='Add exposure')!.click());expect(host.querySelectorAll('[aria-label^="Exposure name"]')).toHaveLength(3);
  act(()=>root.render(<FxCashPlanner/>));expect(host.textContent).toContain('75,500');
  act(()=>Array.from(host.querySelectorAll('button')).find(b=>b.textContent==='Add cash flow')!.click());expect(host.querySelectorAll('input[type="date"]')).toHaveLength(2);
 }finally{act(()=>root.unmount());host.remove();vi.unstubAllGlobals();}
});
