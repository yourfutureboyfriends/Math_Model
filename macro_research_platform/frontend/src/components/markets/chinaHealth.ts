export type CoverageSnapshot={as_of?:number;regions?:{id:string;name:string;observed:number;median_age_s?:number|null;p95_age_s?:number|null}[];providers?:{id:string;name:string;status:string;active:boolean}[]};
export function coverageAlerts(data:CoverageSnapshot|null,error:string|null,now:number){
 if(error)return [{id:'request',kind:'outage',message:'Coverage diagnostics unavailable. No inference about traffic is possible.'}];
 if(!data)return [];
 const out:{id:string;kind:string;message:string}[]=[];
 if(!data.as_of||now-data.as_of>180||data.as_of>now+30)out.push({id:'stale',kind:'stale diagnostics',message:'Coverage snapshot is older than three minutes, future-dated or has no timestamp.'});
 for(const p of data.providers??[])if(p.active&&/failed|unavailable|cap reached/i.test(p.status))out.push({id:p.id,kind:'acquisition issue',message:p.name+': '+p.status});
 for(const r of data.regions??[])if(r.observed===0)out.push({id:r.id,kind:'coverage unknown',message:r.name+': no recent local observations; absence of traffic is not established.'});
 return out;
}
