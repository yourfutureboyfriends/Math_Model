export type Sample = { at: string; ids: string[]; context: string };
export function compareSamples(before: Sample, after: Sample) {
 const a=new Set(before.ids), b=new Set(after.ids);
 return { added:[...b].filter(id=>!a.has(id)).length, absent:[...a].filter(id=>!b.has(id)).length, retained:[...b].filter(id=>a.has(id)).length, comparable:before.context===after.context };
}
