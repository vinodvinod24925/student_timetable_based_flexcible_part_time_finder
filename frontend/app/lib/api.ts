const API=process.env.NEXT_PUBLIC_API_URL||'http://127.0.0.1:8000'
const cookieMode=process.env.NEXT_PUBLIC_AUTH_COOKIE_MODE!=='false'
function csrf(){if(typeof document==='undefined')return '';return document.cookie.split('; ').find(x=>x.startsWith('sf_csrf='))?.slice(8)||''}
export function token(){if(typeof window==='undefined'||cookieMode)return '';return localStorage.getItem('access_token')||''}
export async function request<T=unknown>(path:string,init:RequestInit={}):Promise<T>{
  const headers=new Headers(init.headers)
  if(!(init.body instanceof FormData)&&init.body!==undefined)headers.set('Content-Type','application/json')
  const t=token();if(t)headers.set('Authorization',`Bearer ${t}`)
  if(cookieMode&&init.method&& !['GET','HEAD','OPTIONS'].includes(init.method.toUpperCase())){const c=csrf();if(c)headers.set('X-CSRF-Token',decodeURIComponent(c))}
  const opts:RequestInit={...init,headers,credentials:'include'}
  let r=await fetch(`${API}${path}`,opts)
  if(r.status===401&&typeof window!=='undefined'&&path!=='/api/auth/login'&&path!=='/api/auth/refresh'){
    if(cookieMode){const rr=await fetch(`${API}/api/auth/refresh`,{method:'POST',headers:{'X-CSRF-Token':decodeURIComponent(csrf())},credentials:'include'});if(rr.ok){const retryHeaders=new Headers(headers);const nextCsrf=csrf();if(nextCsrf)retryHeaders.set('X-CSRF-Token',decodeURIComponent(nextCsrf));r=await fetch(`${API}${path}`,{...opts,headers:retryHeaders})}else location.href='/login'}
    else {const refresh=localStorage.getItem('refresh_token');if(refresh){const rr=await fetch(`${API}/api/auth/refresh`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({refresh_token:refresh}),credentials:'include'});if(rr.ok){const pair=await rr.json();localStorage.setItem('access_token',pair.access_token);if(pair.refresh_token)localStorage.setItem('refresh_token',pair.refresh_token);headers.set('Authorization',`Bearer ${pair.access_token}`);r=await fetch(`${API}${path}`,opts)}else{localStorage.clear();location.href='/login'}}}
  }
  if(!r.ok){let detail=`Request failed (${r.status})`;try{const b=await r.json();detail=typeof b.detail==='string'?b.detail:detail}catch{}throw new Error(detail)}
  if(r.status===204)return null as T
  return r.json() as Promise<T>
}
export function setTokens(data:{access_token?:string;refresh_token?:string}){if(cookieMode)return;if(data.access_token)localStorage.setItem('access_token',data.access_token);if(data.refresh_token)localStorage.setItem('refresh_token',data.refresh_token)}
