import { expect, it } from 'vitest';
import { compareSamples } from './trackerWorkspace.lib';
it('compares unique identifiers without claiming arrivals or departures',()=>{
 const r=compareSamples({at:'a',ids:['1','1','2'],context:'same'},{at:'b',ids:['2','3','3'],context:'same'});
 expect(r).toEqual({added:1,absent:1,retained:1,comparable:true});
});
it('flags changed viewport, filter or source context',()=>{
 expect(compareSamples({at:'a',ids:[],context:'source A'},{at:'b',ids:[],context:'source B'}).comparable).toBe(false);
});
it('keeps empty samples as empty observations',()=>{
 expect(compareSamples({at:'a',ids:['1'],context:'same'},{at:'b',ids:[],context:'same'})).toEqual({added:0,absent:1,retained:0,comparable:true});
});
