import {expect,it} from 'vitest';
import {scenario} from './supplyPortfolio.lib';

it('applies a stated shock to the signed economic exposure and preserves known zeros',()=>{
  expect(scenario(100000,'25','-10','Desk estimate')).toBe(-2500);
  expect(scenario(-20000,'25','-10','Desk estimate')).toBe(500);
  expect(scenario(100000,'0','-10','Reviewed exemption')).toBe(0);
  expect(scenario(100000,'25','0','Desk estimate')).toBe(0);
});
it('requires a usable base mark, bounded share, shock and rationale',()=>{
  for(const result of [scenario(null,'25','-10','Reviewed'),scenario(10,'','-10','Reviewed'),
    scenario(10,'101','-10','Reviewed'),scenario(10,'25','','Reviewed'),scenario(10,'25','-10','')]){
    expect(result).toBeNull();
  }
});
