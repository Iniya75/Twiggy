import { FormEvent, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Mic } from 'lucide-react'
import { api } from './api'

export function Landing() {
  return (
    <main className="mx-auto grid min-h-screen max-w-2xl content-center gap-4 p-6 text-center">
      <h1 className="text-4xl font-bold sm:text-6xl">Twiggy Genie</h1>
      <p>Tell Genie what you feel like eating. Review the order, then confirm it.</p>
      <Link className="rounded-lg bg-green-700 px-4 py-3 text-white" to="/signup">Get started</Link>
      <Link to="/login">Log in</Link>
    </main>
  )
}

export function Details() {
  const { id } = useParams()
  const [r, setR] = useState<any>()
  const [error, setError] = useState('')
  useEffect(() => {
    setR(undefined)
    api(`/restaurants/${id}`).then(setR, (e) => setError(e.message))
  }, [id])
  if (!r) return <p role="status">{error || 'Loading…'}</p>
  return (
    <header className="card mb-3">
      <h1 className="text-2xl font-bold">{r.name}</h1>
      <p>{r.description}</p>
      <p>{r.cuisine} · {r.city} · ★ {r.rating} · {r.is_open ? 'Open' : 'Closed'} ({r.open_hours})</p>
      <p>{r.dish_count} dishes · ₹{r.price_min} to ₹{r.price_max}</p>
    </header>
  )
}

export function Profile() {
  const [p, setP] = useState<any>()
  const [note, setNote] = useState('')
  useEffect(() => { api('/profile').then(setP, (e) => setNote(e.message)) }, [])
  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
    const body = {
      full_name: f.full_name || null,
      diet: f.diet || null,
      city: f.city || null,
      address: f.address || null,
      default_budget: f.default_budget ? Number(f.default_budget) : null,
      // Blank with "no allergies" unchecked means not declared.
      allergens: f.none ? [] : f.allergens.trim() ? f.allergens.split(',').map((a) => a.trim()).filter(Boolean) : null,
    }
    try {
      setP(await api('/profile', body, 'PATCH'))
      setNote('Saved')
    } catch (x) { setNote((x as Error).message) }
  }
  if (!p) return <p role="status">{note || 'Loading…'}</p>
  return (
    <form onSubmit={save} className="card grid gap-3">
      <h1 className="text-xl font-bold">Profile and preferences</h1>
      <p>{p.email}</p>
      {['full_name', 'city', 'address', 'default_budget'].map((k) => (
        <label key={k} className="grid capitalize">{k.replace('_', ' ')}
          <input name={k} type={k === 'default_budget' ? 'number' : 'text'} defaultValue={p[k] ?? ''} />
        </label>
      ))}
      <label className="grid">Diet
        <select name="diet" defaultValue={p.diet ?? ''}>
          {['', 'veg', 'nonveg', 'jain', 'eggetarian'].map((d) => <option key={d} value={d}>{d || 'Not set'}</option>)}
        </select>
      </label>
      <label className="grid">Allergens (comma separated)
        <input name="allergens" defaultValue={p.allergens?.join(', ') ?? ''} />
      </label>
      <label><input type="checkbox" name="none" defaultChecked={p.allergens?.length === 0} /> I have no allergies</label>
      <button>Save</button>
      <p role="status">{note}</p>
    </form>
  )
}

export function Budget() {
  const [result, setResult] = useState<any>()
  const [note, setNote] = useState('')
  async function find(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    setNote('Searching…')
    try {
      setResult(await api('/budget/optimize', { budget: Number(f.get('budget')), party_size: Number(f.get('party')) }))
      setNote('')
    } catch (x) { setNote((x as Error).message) }
  }
  return (
    <div className="grid gap-3">
      <h1 className="text-xl font-bold">Smart Budget Optimizer</h1>
      <form onSubmit={find} className="flex flex-wrap gap-2">
        <input name="budget" type="number" min="1" required aria-label="Budget" placeholder="Budget ₹" />
        <input name="party" type="number" min="1" max="6" defaultValue="1" aria-label="People" />
        <button>Find options</button>
      </form>
      <p role="status">{note}</p>
      {result?.options.length === 0 && <p>Nothing fits this budget.</p>}
      {result?.options.map((o: any, n: number) => (
        <Link key={n} to={`/restaurants/${o.restaurant_id}`} className="card">
          <b>{o.restaurant_name} · ₹{o.total}</b>
          <p>{o.dishes.map((d: any) => d.name).join(', ')}</p>
        </Link>
      ))}
      {result?.assumptions.map((a: string) => <p key={a} className="text-xs">{a}</p>)}
    </div>
  )
}

export function Repair({ cart }: { cart: any }) {
  const [items, setItems] = useState<any[]>()
  const [note, setNote] = useState('')
  useEffect(() => setItems(undefined), [cart])
  if (!cart.items.length) return null
  async function run(task: () => Promise<void>) {
    setNote('')
    try { await task() } catch (x) { setNote((x as Error).message) }
  }
  const find = () => run(async () => setItems((await api('/cart/repair/suggestions', undefined, 'POST')).items))
  const apply = (dish_id: string, replacement_id: string, label: string) => run(async () => {
    if (!confirm(`Replace ${label}?`)) return
    await api('/cart/repair/apply', { dish_id, replacement_id })
    dispatchEvent(new Event('cart'))
  })
  return (
    <section aria-label="Cart repair" className="rounded-lg border border-amber-400 bg-amber-50 p-2">
      {cart.issues?.map((i: any, n: number) => <p key={n}>{i.detail}</p>)}
      <button onClick={find}>Check for replacements</button>
      {items?.length === 0 && <p>No items need replacing.</p>}
      {items?.map((i) => (
        <div key={i.dish_id}>
          <b>{i.name}</b>
          <p>{i.reasons.join(' ')}</p>
          {i.alternatives.length === 0 && <p>No suitable replacement. You can remove this item.</p>}
          {i.alternatives.map((d: any) => (
            <button key={d.dish_id} onClick={() => apply(i.dish_id, d.dish_id, `${i.name} with ${d.name}`)}>
              Use {d.name}, ₹{d.price} (change ₹{d.price_difference}, ★ {d.rating})
            </button>
          ))}
        </div>
      ))}
      <p role="status">{note}</p>
    </section>
  )
}

export function Voice({ onText }: { onText: (t: string) => void }) {
  const [rec, setRec] = useState<any>()
  const [lang, setLang] = useState(localStorage.getItem('lang') ?? 'en-IN')
  const [note, setNote] = useState('')
  useEffect(() => () => rec?.abort(), [rec])
  const Recognition = (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition
  if (!Recognition) return <small>Voice input is not supported here.</small>
  function toggle() {
    if (rec) return rec.stop()
    const r = new Recognition()
    r.lang = lang
    // Fills the box only; the user edits it and presses Send.
    r.onresult = (e: any) => onText(e.results[0][0].transcript)
    r.onerror = (e: any) => setNote(e.error === 'not-allowed' ? 'Microphone permission denied' : e.error)
    r.onend = () => setRec(undefined)
    setNote('')
    setRec(r)
    r.start()
  }
  return (
    <>
      <select aria-label="Voice language" value={lang} onChange={(e) => { setLang(e.target.value); localStorage.setItem('lang', e.target.value) }}>
        <option value="en-IN">English</option>
        <option value="ta-IN">தமிழ்</option>
      </select>
      <button type="button" aria-label={rec ? 'Stop' : 'Speak'} onClick={toggle}>{rec ? '■' : <Mic size={18} />}</button>
      <small role="status">{note}</small>
    </>
  )
}

export function speak(text: string) {
  if (!('speechSynthesis' in window)) return
  speechSynthesis.cancel()
  const u = new SpeechSynthesisUtterance(text)
  u.lang = /[\u0B80-\u0BFF]/.test(text) ? 'ta-IN' : 'en-IN'
  speechSynthesis.speak(u)
}
