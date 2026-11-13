import { recentFix, validPosition } from './trackerQuality';
export type ViewBounds={west:number;east:number;south:number;north:number};
export function insideView(lon:number,lat:number,b:ViewBounds){
 const width=b.east-b.west;
 return validPosition(lon,lat)&&lat>=b.south&&lat<=b.north&&(Math.abs(width)>=360||((lon-b.west)%360+360)%360<=((width%360)+360)%360);
}
export function distanceKm(a:number[],b:number[]){
 const r=Math.PI/180,h=Math.sin((b[1]-a[1])*r/2)**2+Math.cos(a[1]*r)*Math.cos(b[1]*r)*Math.sin((b[0]-a[0])*r/2)**2;
 return 12742*Math.asin(Math.sqrt(Math.min(1,Math.max(0,h))));
}
/** Input schema: longitude, latitude, altitude, Unix fix time. Never append a projected marker. */
export function flightTrack(value:unknown,now:number){
 const rows=(Array.isArray(value)?value:[]).filter((p:unknown):p is number[]=>Array.isArray(p)&&validPosition(p[0],p[1])&&recentFix(p[3],now,86400)).sort((a,b)=>a[3]-b[3]);
 const segments:number[][][]=[];let breaks=0;
 for(const row of rows){const last=segments[segments.length-1],prev=last?.[last.length-1];if(!prev){segments.push([row]);continue;}
 const seconds=row[3]-prev[3];if(seconds<=0)continue;
 if(seconds>600||distanceKm(prev,row)/(seconds/3600)>2222.4){segments.push([row]);breaks++;}else last.push(row);
 }
 return {segments:segments.filter(s=>s.length>1),breaks,points:rows.length};
}
export function exportObservations(kind:string,rows:unknown[],context:unknown){
 const blob=new Blob([JSON.stringify({kind,exported_at:new Date().toISOString(),context,observations:rows},null,2)],{type:'application/json'});
 const u=URL.createObjectURL(blob),a=document.createElement('a');a.href=u;a.download=kind+'-observations.json';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);
}
