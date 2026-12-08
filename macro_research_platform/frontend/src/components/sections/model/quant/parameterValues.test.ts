import {expect,it} from 'vitest';
import {parameterValues} from './parameterValues';

it('expands bounded numeric ranges and preserves categorical lists',()=>{
  expect(parameterValues('0.1..0.3:0.1')).toEqual([.1,.2,.3]);
  expect(parameterValues('5..0:-2')).toEqual([5,3,1]);
  expect(parameterValues('long, flat, long')).toEqual(['long','flat']);
});
it('rejects invalid or oversized sweeps before submitting jobs',()=>{
  for(const input of ['1..3:-1','1..3:0','1..21:1','1..3']) expect(()=>parameterValues(input)).toThrow();
});
