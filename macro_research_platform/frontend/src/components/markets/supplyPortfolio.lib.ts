export function scenario(value:number|null, share:string, shock:string, basis:string) {
  const weight=Number(share),change=Number(shock);
  if(value==null || !Number.isFinite(value) || !share.trim() || !shock.trim() || !basis.trim()
    || !Number.isFinite(weight) || weight<0 || weight>100 || !Number.isFinite(change) || change < -100) return null;
  const result=value*(weight/100)*(change/100);
  if (result===0) return 0;
  return Number.isFinite(result)?result:null;
}
