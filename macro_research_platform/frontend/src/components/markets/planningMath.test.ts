import { expect, it } from 'vitest';
import { executionPlan, fxPlan, stressPlan } from './planningMath';
it('budgets one-way spread crossing separately from additional slippage',()=>{
 const r=executionPlan(100,10000,1000000,0.5,10,5,20)!;
 expect(r.sessions).toBe(2);expect(r.spreadCost).toBe(500);expect(r.slippageCost).toBe(500);expect(r.totalCost).toBe(1020);
 expect(executionPlan(100,1,0,5,1,1,0)).toBeNull();expect(executionPlan(100,1,100,101,1,1,0)).toBeNull();
});
it('models signed exposures without normalizing incomplete portfolios',()=>{
 const r=stressPlan(100000,[{name:'Long',weight:60,shock:-10},{name:'Short',weight:-20,shock:-10}])!;
 expect(r.net).toBe(40);expect(r.gross).toBe(80);expect(r.pnl).toBe(-4000);expect(r.returnPct).toBe(-4);
 expect(stressPlan(1,[{name:'x',weight:NaN,shock:0}])).toBeNull();
});
it('nets only matching settlement dates and handles receipts and payments',()=>{
 const r=fxPlan([{date:'2026-12-01',amount:100},{date:'2026-12-01',amount:-40},{date:'2026-12-02',amount:-100}],.8,.79,50,-10)!;
 expect(r).toHaveLength(2);expect(r[0].net).toBe(60);expect(r[0].hedgedBase).toBeCloseTo(45.3);expect(r[1].hedgedBase).toBeCloseTo(-75.5);
});
it('zero and full hedges reach their respective settlement endpoints',()=>{
 const rows=[{date:'2026-12-01',amount:100}];
 expect(fxPlan(rows,.8,.79,0,-10)![0].hedgedBase).toBeCloseTo(72);
 expect(fxPlan(rows,.8,.79,100,-10)![0].hedgedBase).toBeCloseTo(79);
 expect(fxPlan(rows,.8,.79,101,-10)).toBeNull();expect(fxPlan(rows,.8,.79,50,-100)).toBeNull();
});

it('rejects impossible settlement dates and overflowing calculations',()=>{
 expect(fxPlan([{date:'2026-02-30',amount:1}],1,1,50,0)).toBeNull();
 expect(executionPlan(1e308,1e308,1,1,1,1,0)).toBeNull();
 expect(stressPlan(1e308,[{name:'x',weight:500,shock:1000}])).toBeNull();
});
