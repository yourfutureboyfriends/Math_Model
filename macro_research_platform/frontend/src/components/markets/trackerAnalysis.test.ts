import {expect,it} from 'vitest';
import {flightTrack,insideView} from './trackerAnalysis';
it('handles wrapped and shifted viewports',()=>{
 expect(insideView(-175,0,{west:170,east:-170,south:-10,north:10})).toBe(true);
 expect(insideView(0,0,{west:170,east:-170,south:-10,north:10})).toBe(false);
 expect(insideView(-175,0,{west:530,east:550,south:-10,north:10})).toBe(true);
 expect(insideView(0,0,{west:-180,east:180,south:-90,north:90})).toBe(true);
});
it('keeps dateline legs and breaks gaps and impossible jumps',()=>{
 const now=1800000000;
 const r=flightTrack([[179.9,0,10000,now-1000],[-179.9,0,10000,now-940],[-179.8,0,10000,now-900],[0,0,10000,now-890],[0.1,0,10000,now-100],[0.2,0,10000,now-40],[0,91,0,now]],now);
 expect(r.segments.map(s=>s.length)).toEqual([3,2]);expect(r.breaks).toBe(2);expect(r.points).toBe(6);
});
it('does not invent absent or duplicate timestamps',()=>{
 expect(flightTrack([[1,2,300],[2,3,300]],1000).segments).toEqual([]);
 expect(flightTrack([[1,2,300,990],[2,3,300,990]],1000).segments).toEqual([]);
});
