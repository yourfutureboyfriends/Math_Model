import {expect,it} from 'vitest';
import {decisions,inputAudit} from './auditMath';
it('scores binary pairs, preserves unknowns and uses the same cohort for both baselines',()=>{
 const r=decisions({months:['2020-01','2020-02','2020-03','2020-04','2020-05'],outcome:[1,0,1,0,null],models:{m:[.5,.8,.2,.1,.9]}},'m',.5,2,5)!;
 expect([r.tp,r.fp,r.fn,r.tn,r.excluded]).toEqual([1,1,1,1,1]);expect(r.cost).toBe(7);expect(r.alwaysNo).toBe(10);expect(r.alwaysYes).toBe(4);expect(r.precision).toBe(.5);
});
it('withholds undefined metrics and excludes duplicate months and invalid probabilities',()=>{
 const r=decisions({months:['2020-01','2020-01','2020-03'],outcome:[1,0,0],models:{m:[.9,.8,NaN]}},'m',.5,1,1)!;
 expect(r.count).toBe(0);expect(r.precision).toBeNull();expect(r.recall).toBeNull();expect(r.excluded).toBe(3);
 expect(decisions({months:[],outcome:[],models:{}},'m',2,1,1)).toBeNull();
});
it('audits finite values without substituting zeros',()=>{
 const r=inputAudit({months:['2020-01','2020-02','2020-03'],features:['x','y'],values:[[0,null],[NaN,2],[3,Infinity]]});
 expect(r[0]).toMatchObject({valid:2,missing:1,min:0,max:3,latest:3});expect(r[1]).toMatchObject({valid:1,missing:2,last:'2020-02'});
});
