import { FormEvent, useCallback, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import { api, token } from './api'
import { Budget, Details, Landing, Profile, Repair, Voice, speak } from './pages'
import './index.css'

const rs = (v: unknown) => `₹${Number(v).toFixed(2)}`

function useLoad(path: string) {
  const [data, setData] = useState<any>()
  const [error, setError] = useState('')
  const load = useCallback(() => {
    api(path).then((d) => { setData(d); setError('') }, (e) => setError(e.message))
  }, [path])
  useEffect(load, [load])
  return { data, error, load }
}

const State = ({ error }: { error: string }) => <p role="status">{error || 'Loading…'}</p>

function Auth({ signup }: { signup?: boolean }) {
  const [error, setError] = useState('')
  const go = useNavigate()
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    try {
      const body = Object.fromEntries(new FormData(e.currentTarget))
      const r = await api(signup ? '/auth/signup' : '/auth/login', body)
      sessionStorage.setItem('tg', r.access_token)
      go('/chat')
    } catch (x) { setError((x as Error).message) }
  }
  return (
    <form onSubmit={submit} className="card mx-auto mt-20 grid max-w-sm gap-3">
      <h1 className="text-2xl font-bold">Twiggy Genie</h1>
      <input name="email" type="email" placeholder="Email" required />
      <input name="password" type="password" placeholder="Password" minLength={signup ? 8 : 1} required />
      <button>{signup ? 'Sign up' : 'Log in'}</button>
      {error && <p role="alert">{error}</p>}
      <Link to={signup ? '/login' : '/signup'}>{signup ? 'Have an account? Log in' : 'Create an account'}</Link>
    </form>
  )
}

function Restaurants() {
  const [q, setQ] = useState('')
  const [veg, setVeg] = useState(false)
  const { data, error } = useLoad(`/restaurants?vegetarian=${veg}${q ? `&q=${encodeURIComponent(q)}` : ''}`)
  return (
    <div className="grid gap-3">
      <input placeholder="Search restaurants" value={q} onChange={(e) => setQ(e.target.value)} />
      <label><input type="checkbox" checked={veg} onChange={(e) => setVeg(e.target.checked)} /> Vegetarian</label>
      {error || !data ? <State error={error} /> : data.items.length === 0 ? <p>No matches.</p> :
        data.items.map((r: any) => (
          <Link key={r.id} to={`/restaurants/${r.id}`} className="card">
            <b>{r.name}</b>
            <p>{r.cuisine} · {r.city} · ★ {r.rating} · {r.is_open ? 'Open' : 'Closed'}</p>
          </Link>
        ))}
    </div>
  )
}

function Menu() {
  const { id } = useParams()
  const { data, error } = useLoad(`/restaurants/${id}/menu?page_size=100`)
  const [note, setNote] = useState('')
  const [passport, setPassport] = useState<any>()
  const fail = (e: Error) => setNote(e.message)
  if (!data) return <State error={error} />
  return (
    <div className="grid gap-3">
      <h2 className="text-xl font-bold">Menu</h2>
      <p role="status">{note}</p>
      {passport && (
        <div className="card">
          <b>Food Safety Passport: {passport.dish_name}</b>
          <p>{passport.status}</p>
          <p>Diet: {passport.diet.status} · Jain: {passport.jain.status} · Allergens: {passport.allergens.status}</p>
          <p>Listed allergens: {passport.allergens.listed_allergens?.join(', ') || (passport.allergens.listed_allergens ? 'none listed' : 'unknown')}</p>
          <p>Your conflicts: {passport.allergens.matched.join(', ') || 'none found in listed data'}</p>
          <p>{passport.ingredient_metadata.note}</p>
          <p>{passport.reasons.join('; ')}</p>
          <p>{passport.cross_contamination.note}</p>
        </div>
      )}
      {data.items.map((d: any) => (
        <div key={d.id} className="card flex flex-wrap items-center gap-2">
          <span className="mr-auto">{d.name} · {rs(d.price)}</span>
          <button onClick={() => api('/food-safety/passport', { dish_id: d.id }).then(setPassport, fail)}>Safety</button>
          <button disabled={!data.orderable}
            onClick={() => api('/cart/items', { dish_id: d.id, quantity: 1 }).then(() => {
              setNote('Added to cart')
              dispatchEvent(new Event('cart'))
            }, fail)}>Add</button>
        </div>
      ))}
    </div>
  )
}

function Cart() {
  const { data, error, load } = useLoad('/cart')
  const [preview, setPreview] = useState<any>()
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const refresh = () => { setPreview(undefined); load() }
    addEventListener('cart', refresh)
    return () => removeEventListener('cart', refresh)
  }, [load])
  async function run(task: () => Promise<unknown>) {
    setBusy(true)
    setNote('')
    try { await task() } catch (e) { setNote((e as Error).message) }
    setBusy(false)
  }
  const quantity = (item: string, n: number) => run(async () => {
    await api(`/cart/items/${item}`, n ? { quantity: n } : undefined, n ? 'PATCH' : 'DELETE')
    setPreview(undefined)
    load()
  })
  const place = () => run(async () => {
    const id = preview.confirmation_id
    if (preview.requires_high_value_confirmation) {
      if (!confirm(`This is a high-value order of ${rs(preview.total)}. Approve it?`)) return
      await api('/orders/confirm-high-value', { confirmation_id: id, total: preview.total })
    }
    const order = await api('/orders', { confirmation_id: id })
    setPreview(undefined)
    setNote(`Order #${order.id} placed`)
    load()
  })
  if (!data) return <State error={error} />
  const c = preview ?? data
  return (
    <aside className="card grid content-start gap-2">
      <h2 className="font-bold">{preview ? 'Order preview' : 'Cart'}</h2>
      <Repair cart={data} />
      {c.items.length === 0 && <p>Your cart is empty.</p>}
      {c.items.map((i: any) => (
        <div key={i.item_id}>
          {i.name} · {i.quantity} × {rs(i.unit_price)}
          <p className="text-xs">{i.safety_status}</p>
          <button aria-label={`Less ${i.name}`} disabled={busy} onClick={() => quantity(i.item_id, i.quantity - 1)}>−</button>{' '}
          <button aria-label={`More ${i.name}`} disabled={busy} onClick={() => quantity(i.item_id, i.quantity + 1)}>+</button>
        </div>
      ))}
      <p>Subtotal {rs(c.subtotal)}<br />Delivery {rs(c.delivery_fee)}<br /><b>Total {rs(c.total)}</b></p>
      {c.eta && <p>ETA {c.eta.total_minutes} min</p>}
      {preview && <p>To: {preview.delivery_address}<br />{preview.allergen_validation.note}</p>}
      {preview
        ? <button disabled={busy} onClick={place}>Confirm order</button>
        : <button disabled={busy || !c.items.length} onClick={() => run(async () => setPreview(await api('/orders/preview', {})))}>Preview order</button>}
      <p role="status">{note}</p>
    </aside>
  )
}

function Chat() {
  const [messages, setMessages] = useState<any[]>([])
  const [id, setId] = useState<number>()
  const [text, setText] = useState<string>(useLocation().state?.draft ?? '')
  const [busy, setBusy] = useState(false)
  async function send(e: FormEvent) {
    e.preventDefault()
    const message = text.trim()
    if (!message) return
    setText('')
    setBusy(true)
    setMessages((m) => [...m, { role: 'user', text: message }])
    try {
      const r = await api('/genie/chat', { message, ...(id && { conversation_id: id }) })
      setId(r.conversation_id)
      setMessages((m) => [...m, {
        role: 'assistant', text: r.error?.message ?? r.reply, tools: r.tool_calls,
        preview: r.preview, high: r.high_value_confirmation,
      }])
      dispatchEvent(new Event('cart'))
    } catch (x) {
      setMessages((m) => [...m, { role: 'assistant', text: (x as Error).message }])
    }
    setBusy(false)
  }
  return (
    <div className="grid gap-3">
      <h1 className="text-xl font-bold">What would you like to eat?</h1>
      <button onClick={() => { setMessages([]); setId(undefined) }} disabled={busy}>New conversation</button>
      {messages.map((m, n) => (
        <div key={n} className="card whitespace-pre-wrap">
          <b>{m.role === 'user' ? 'You' : 'Genie'}</b>
          <p>{m.text}</p>
          {m.role === 'assistant' && <button onClick={() => speak(m.text)}>Read aloud</button>}
          {m.tools?.map((t: any, k: number) => <p key={k} className="text-xs">{t.ok ? '✓' : '✗'} {t.name}</p>)}
          {m.preview && <p>Preview total {rs(m.preview.total)}. Reply “yes” to place the order.</p>}
          {m.high && <button onClick={(e) => {
            const b = e.currentTarget
            api('/orders/confirm-high-value', m.high).then(() => { b.textContent = 'Approved. Now reply yes.' }, (x) => { b.textContent = x.message })
          }}>Approve high-value order {rs(m.high.total)}</button>}
        </div>
      ))}
      {busy && <p role="status">Genie is thinking…</p>}
      <form onSubmit={send} className="flex flex-wrap gap-2">
        <input className="min-w-0 flex-1" value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} placeholder="Ask Genie" />
        <Voice onText={setText} />
        <button disabled={busy}>Send</button>
      </form>
    </div>
  )
}

function Orders() {
  const { data, error } = useLoad('/orders')
  if (!data) return <State error={error} />
  return (
    <div className="grid gap-3">
      {data.items.length === 0 && <p>No orders yet.</p>}
      {data.items.map((o: any) => (
        <Link key={o.id} to={`/orders/${o.id}`} className="card">#{o.id} {o.restaurant_name} · {o.status} · {rs(o.total)}</Link>
      ))}
    </div>
  )
}

function Tracking() {
  const { id } = useParams()
  const { data, error, load } = useLoad(`/orders/${id}`)
  useEffect(() => {
    const timer = setInterval(load, 10000)
    return () => clearInterval(timer)
  }, [load])
  if (!data) return <State error={error} />
  return (
    <div className="card">
      <h1 className="font-bold">Order #{data.id}: {data.status}</h1>
      {data.history.map((h: any, n: number) => <p key={n}>{h.status} · {new Date(h.changed_at).toLocaleString()}</p>)}
      <p>{data.notice}</p>
    </div>
  )
}

function Layout() {
  if (!token()) return <Navigate to="/login" replace />
  return (
    <div className="mx-auto grid max-w-7xl gap-4 p-4 md:grid-cols-[180px_1fr] lg:grid-cols-[180px_1fr_300px]">
      <nav className="flex flex-wrap content-start gap-3 md:flex-col">
        <b>Twiggy Genie</b>
        <Link to="/chat">Genie chat</Link>
        <Link to="/budget">Budget</Link>
        <Link to="/profile">Profile</Link>
        <Link to="/restaurants">Restaurants</Link>
        <Link to="/orders">Orders</Link>
        <button onClick={() => api('/auth/logout', undefined, 'POST').finally(() => { sessionStorage.clear(); location.assign('/login') })}>Log out</button>
      </nav>
      <main className="min-w-0">
        <Routes>
          <Route path="chat" element={<Chat />} />
          <Route path="profile" element={<Profile />} />
          <Route path="budget" element={<Budget />} />
          <Route path="restaurants" element={<Restaurants />} />
          <Route path="restaurants/:id" element={<><Details /><Menu /></>} />
          <Route path="orders" element={<Orders />} />
          <Route path="orders/:id" element={<Tracking />} />
        </Routes>
      </main>
      <Cart />
    </div>
  )
}

createRoot(document.getElementById('root')!).render(
  <BrowserRouter>
    <Routes>
      <Route path="/login" element={<Auth key="in" />} />
      <Route path="/signup" element={<Auth key="up" signup />} />
      <Route path="/" element={token() ? <Navigate to="/chat" replace /> : <Landing />} />
      <Route path="/*" element={<Layout />} />
    </Routes>
  </BrowserRouter>,
)
