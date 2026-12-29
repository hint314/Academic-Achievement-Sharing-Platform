import { get, type Achievement, type Detail, type PublicScholar, type Statistics } from './api'

export type Mode = 'paper' | 'scholar' | 'institution'
export type Work = Pick<Achievement, 'id'|'title'|'year'>
export interface Vertex {
  id:string; name:string; year?:number|null; label?:string
  evidence:string; works:Work[]
}
export interface Edge { a:string; b:string; weight:number }
export interface Graph { nodes:Vertex[]; edges:Edge[]; scope:string }
export interface Choice { id:string; name:string; hint:string }
export interface Group { id:string; name:string; works:Work[] }
const ignore = new Set('a an for the review an with from of to in on as and using new approach is by via based its that at or into this through some are use between towards study analysis using their of how can applications'.split(' '))

function terms(text:string) {
  const words = text.toLowerCase().match(/[\p{Script=Han}]+|[\p{L}\d]+/gu) || []
  return [...new Set(words.flatMap(w => /[\p{Script=Han}]/u.test(w)
    ? Array.from(w.slice(1),(_,i)=>w.slice(i,i+2)) : w.length>1 && !ignore.has(w) ? [w] : []))]
}

export function paperGraph(seed:Work, pool:Work[], topic:string):Graph {
  const docs = [seed,...new Map(pool.filter(w=>w.id!==seed.id).map(w=>[w.id,w])).values()]
  const tokens = docs.map(d=>terms(d.title))
  const freq = new Map<string,number>()
  for (const list of tokens) for (const word of list) freq.set(word,(freq.get(word) || 0)+1)
  const weight = (w:string) => 1 + Math.log((docs.length+1)/((freq.get(w)||0)+1))
  const norm = tokens.map(list=>Math.sqrt(list.reduce((s,w)=>s+weight(w)**2,0)) || 1)
  function compare(i:number,j:number) {
    const shared = tokens[i]!.filter(w=>tokens[j]!.includes(w))
    const score = shared.reduce((s,w)=>s+weight(w)**2,0)/(norm[i]!*norm[j]!)
    return {shared,score}
  }
  // 候选来自同主题或同一检索结果。连线按题名词向量余弦相似度计算，不推断引用关系。
  const neighbors = docs.slice(1).map((work,i)=>({work,index:i+1,...compare(0,i+1)}))
    .filter(row=>row.shared.length || topic)
    .sort((a,b)=>b.score-a.score).slice(0,18)
  const indices = [0,...neighbors.map(r=>r.index)]
  const nodes = indices.map((idx,i)=>{
    const w=docs[idx]!, row=neighbors[i-1]
    const distinctive=tokens[idx]!.filter(t=>!tokens[0]!.includes(t)).sort((a,b)=>weight(b)-weight(a))
    const word=distinctive[0] || tokens[idx]![0] || w.title
    const label=w.title.split(/[\s,.:]+/).find(v=>v.toLowerCase().includes(word)) || word
    const clue=row?.shared.slice(0,6).join(' · ')
    return {id:w.id,name:w.title,year:w.year,label:i ? label : '起点论文',works:[],
      evidence:i ? (clue ? '共同题名词　'+clue : '共同主题　'+topic) : topic}
  })
  const edges:Edge[] = neighbors.map(r=>({a:seed.id,b:r.work.id,weight:r.score}))
  // 每篇论文只补充最相近的一条横向联系，避免把公共检索词画成全连接图。
  for (const i of indices.slice(1)) {
    const match = indices.slice(1).filter(j=>i!==j).map(j=>({j,...compare(i,j)}))
      .filter(m=>m.shared.some(w=>!tokens[0]!.includes(w)) && m.score>.12)
      .sort((a,b)=>b.score-a.score)[0]
    if (!match) continue
    const a=docs[i]!.id,b=docs[match.j]!.id
    if (!edges.some(e=>e.a===b&&e.b===a)) edges.push({a,b,weight:match.score})
  }
  return {nodes,edges,scope:topic ? '同一研究主题内按题名相似度排序' : '依据公开论文题名的共同用词关联'}
}

export function collaboration(groups:Group[], scope:string):Graph {
  const root=groups[0]!
  const unique=(list:Work[])=>[...new Map(list.map(w=>[w.id,w])).values()]
  const base=unique(root.works)
  const ids=new Set(base.map(w=>w.id))
  const adjacent=groups.slice(1).map(g=>({...g,works:unique(g.works.filter(w=>ids.has(w.id)))}))
    .filter(g=>g.id!==root.id && g.works.length).sort((a,b)=>b.works.length-a.works.length).slice(0,18)
  const nodes=[{...root,works:base},...adjacent].map((g,i)=>({...g,evidence:i?'与起点共同署名':'图中涉及的论文'}))
  const edges:Edge[]=[]
  nodes.forEach((n,i)=>{
    const papers=new Set(n.works.map(w=>w.id))
    for (const other of nodes.slice(i+1)) {
      const weight=other.works.filter(w=>papers.has(w.id)).length
      if (weight) edges.push({a:n.id,b:other.id,weight})
    }
  })
  return {nodes,edges,scope}
}

export async function papers(q:string) {
  const result=await get<{items:Achievement[]}>('/achievements?'+new URLSearchParams({
    q,achievement_type:'paper',sort:'relevance',page_size:'100',
  }))
  return result.items.filter(r=>!r.synthetic)
}
export async function related(id:string) {
  const seed=await get<Detail>('/achievements/'+id)
  if(seed.synthetic || seed.achievement_type!=='paper') throw Error('仅支持公开的非模拟论文')
  const topic=seed.fields?.[0]
  if(topic) {
    const stats=await get<Statistics>('/statistics').catch(()=>undefined)
    const group=stats?.by_field.find(f=>f.label===topic)
    if(group) {
      const data=await get<{items:Achievement[]}>('/achievements?'+new URLSearchParams({
        field_id:group.key,achievement_type:'paper',sort:'newest',page_size:'100',
      }))
      const pool=data.items.filter(w=>!w.synthetic)
      if(pool.some(w=>w.id!==id))return paperGraph(seed,pool,topic)
    }
  }
  const word=terms(seed.title).sort((a,b)=>b.length-a.length)[0]
  return paperGraph(seed,word?await papers(word):[],'')
}

export async function scholars(id:string, active:()=>boolean) {
  const person=await get<PublicScholar>('/scholars/'+id)
  const rows=person.items.filter(w=>w.achievement_type==='paper'&&!w.synthetic).slice(0,8)
  const details:Detail[]=[]
  let failed=0
  for(let i=0;i<rows.length && active();i+=3) {
    const batch=await Promise.allSettled(rows.slice(i,i+3).map(w=>get<Detail>('/achievements/'+w.id)))
    for(const entry of batch) {
      if(entry.status==='rejected'){failed++;continue}
      const d=entry.value
      if(!d.synthetic && d.achievement_type==='paper' && d.authors.some(a=>a.id===id && a.role==='AUTHOR')) details.push(d)
    }
  }
  if(rows.length && failed===rows.length) throw Error('论文署名加载失败')
  const groups=new Map<string,Group>()
  groups.set(id,{id,name:person.name,works:[]})
  for(const d of details) for(const author of d.authors) {
    if(author.role!=='AUTHOR')continue
    if(!groups.has(author.id))groups.set(author.id,{id:author.id,name:author.name,works:[]})
    groups.get(author.id)!.works.push(d)
  }
  return collaboration([...groups.values()], '依据最近 '+details.length+' 篇可核对署名的公开论文'+(failed?'，另有 '+failed+' 篇未能读取':''))
}
