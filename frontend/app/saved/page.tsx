'use client'
import Link from 'next/link'
import {useEffect,useState} from 'react'
import {request} from '../lib/api'
type SavedJob={id:number;title:string;category:string;work_mode:string;status:string}
export default function Saved(){const[items,setItems]=useState<SavedJob[]>([]),[error,setError]=useState('');useEffect(()=>{request<SavedJob[]>('/api/jobs/saved').then(setItems).catch((e:unknown)=>setError(e instanceof Error?e.message:'Unable to load saved jobs'))},[]);return <><nav className="nav"><Link href="/dashboard"><b>StudentFlex AI</b></Link><Link href="/applications">Applications →</Link></nav><main className="wrap"><h1>Saved jobs</h1>{error&&<p className="error">{error}</p>}{items.length===0&&!error&&<p className="muted">No saved jobs yet.</p>}<div className="grid">{items.map(j=><article className="card" key={j.id}><h2>{j.title}</h2><p className="muted">{j.category} · {j.work_mode} · {j.status}</p><Link className="btn" href="/applications">Track application</Link></article>)}</div></main></>}
