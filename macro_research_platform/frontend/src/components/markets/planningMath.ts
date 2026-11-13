export function executionPlan(price:number,quantity:number,adv:number,participation:number,spreadBps:number,slippageBps:number,commission:number){
 if(![price,quantity,adv,participation,spreadBps,slippageBps,commission].every(Number.isFinite)||price<=0||quantity<=0||adv<=0||participation<=0||participation>100||spreadBps<0||slippageBps<0||commission<0)return null;
 const notional=price*quantity,capacity=adv*participation/100;
 if(![notional,capacity,quantity/capacity,notional*(spreadBps/2+slippageBps)/10000+commission].every(Number.isFinite)||capacity<=0)return null;
 return {notional,capacity,sessions:Math.ceil(quantity/capacity),advPct:quantity/adv*100,spreadCost:notional*spreadBps/20000,slippageCost:notional*slippageBps/10000,commission,totalCost:notional*(spreadBps/2+slippageBps)/10000+commission};
}
export type StressRow={name:string;weight:number;shock:number};
export function stressPlan(nav:number,rows:StressRow[]){
 if(!Number.isFinite(nav)||nav<=0||!rows.length||rows.some(r=>!r.name.trim()||![r.weight,r.shock].every(Number.isFinite)||Math.abs(r.weight)>500||r.shock< -100||r.shock>1000))return null;
 const contributions=rows.map(r=>({...r,contributionPct:r.weight*r.shock/100,pnl:nav*r.weight*r.shock/10000}));
 if(contributions.some(r=>!Number.isFinite(r.pnl))||!Number.isFinite(contributions.reduce((a,r)=>a+r.pnl,0)))return null;
 return {contributions,net:rows.reduce((a,r)=>a+r.weight,0),gross:rows.reduce((a,r)=>a+Math.abs(r.weight),0),pnl:contributions.reduce((a,r)=>a+r.pnl,0),returnPct:contributions.reduce((a,r)=>a+r.contributionPct,0)};
}
export type CashFlow={date:string;amount:number};
export function fxPlan(rows:CashFlow[],spot:number,forward:number,ratio:number,shock:number){
 if(![spot,forward,ratio,shock].every(Number.isFinite)||spot<=0||forward<=0||ratio<0||ratio>100||shock<=-100||!rows.length||rows.some(r=>!/^\d{4}-\d{2}-\d{2}$/.test(r.date)||!Number.isFinite(Date.parse(r.date))||new Date(r.date).toISOString().slice(0,10)!==r.date||!Number.isFinite(r.amount)))return null;
 const totals=new Map<string,number>();for(const row of rows)totals.set(row.date,(totals.get(row.date)??0)+row.amount);
 const result=[...totals].sort(([a],[b])=>a.localeCompare(b)).map(([date,net])=>{const hedged=net*ratio/100,residual=net-hedged,shockedSpot=spot*(1+shock/100);return {date,net,hedged,residual,unhedgedBase:net*shockedSpot,hedgedBase:hedged*forward+residual*shockedSpot,referenceBase:net*spot};});
 return result.some(r=>![r.net,r.hedged,r.residual,r.unhedgedBase,r.hedgedBase,r.referenceBase].every(Number.isFinite))?null:result;
}
