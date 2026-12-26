import { useEffect, useRef, useState } from 'react'
import { ArrowUp, BadgeCheck, CircleHelp, Clock3, Leaf, LogOut, MapPin, MessageCircle, Plus, ShieldCheck, ShoppingBag, Sparkles, Utensils, X } from 'lucide-react'

// Vercel Services routes /api to FastAPI on this same origin. Local Vite uses a dev proxy.
const API = import.meta.env.VITE_API_URL || ''
type Address = { id: number; label: string; line: string; city: string; is_default: boolean; lat?: number; lng?: number }
type Profile = { id: number; email: string; diet: string; allergens: string[]; city: string; budget: number; personalization_enabled: boolean; favorite_cuisines: string[]; addresses: Address[] }
type Cart = { items: { dish_id: string; name: string; quantity: number; unit_price: number; line_total: number }[]; total: number; budget: number; within_budget: boolean }
type Trace = { name: string; arguments: unknown; result: unknown; is_error: boolean }
type Message = { role: 'user' | 'assistant'; text: string; trace?: Trace[] }

async function api(path: string, token: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers)
  headers.set('Content-Type', 'application/json')
  headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(`${API}${path}`, { ...init, headers })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail?.message || body.detail || `Request failed (${response.status})`)
  }
  return response.json()
}

export default function App() {
  const [token, setToken] = useState(localStorage.getItem('twiggy_token') || '')
  const [profile, setProfile] = useState<Profile | null>(null)
  const [mode, setMode] = useState<'login' | 'signup'>('signup')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [diet, setDiet] = useState('veg')
  const [allergens, setAllergens] = useState('')
  const [city, setCity] = useState('Bengaluru')
  const [budget, setBudget] = useState('500')
  const [address, setAddress] = useState('')
  const [messages, setMessages] = useState<Message[]>([])
  const [conversationId, setConversationId] = useState('')
  const [cart, setCart] = useState<Cart | null>(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [awaitingConfirmation, setAwaitingConfirmation] = useState(false)
  const [orders, setOrders] = useState<any[]>([])
  const [editingProfile, setEditingProfile] = useState(false)
  const [profileDraft, setProfileDraft] = useState({ diet: 'veg', allergens: '', city: '', budget: '500', personalization_enabled: false, favorite_cuisines: '' })
  const [newAddress, setNewAddress] = useState('')
  const [newAddressLat, setNewAddressLat] = useState('')
  const [newAddressLng, setNewAddressLng] = useState('')
  const [selectedAddressId, setSelectedAddressId] = useState<number | null>(null)
  const [profileBusy, setProfileBusy] = useState(false)
  const tail = useRef<HTMLDivElement>(null)

  useEffect(() => { tail.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages, busy])
  useEffect(() => {
    if (!token) return
      api('/api/auth/me', token).then((data) => { setProfile(data); setProfileDraft({ diet: data.diet, allergens: data.allergens.join(', '), city: data.city, budget: String(data.budget), personalization_enabled: data.personalization_enabled, favorite_cuisines: data.favorite_cuisines.join(', ') }); return refreshCart(token) })
      .catch(() => { localStorage.removeItem('twiggy_token'); setToken('') })
  }, [token])

  async function refreshCart(auth = token) {
    const [nextCart, nextOrders] = await Promise.all([api('/api/cart', auth), api('/api/orders', auth)])
    setCart(nextCart); setOrders(nextOrders)
    setSelectedAddressId(nextCart?.delivery_address_id ?? null)
  }

  async function setCartAddress(addressId: number) {
    if (!token) return
    try {
      await api('/api/cart/address', token, { method: 'PUT', body: JSON.stringify({ address_id: addressId }) })
      setSelectedAddressId(addressId)
      await refreshCart(token)
    } catch (err) { setError(err instanceof Error ? err.message : 'Could not select address') }
  }

  async function saveProfile(e: React.FormEvent) {
    e.preventDefault(); setProfileBusy(true); setError('')
    try {
      const data = await api('/api/profile', token, { method: 'PATCH', body: JSON.stringify({
        diet: profileDraft.diet, allergens: profileDraft.allergens.split(',').map(x => x.trim()).filter(Boolean),
        city: profileDraft.city.trim(), budget: Number(profileDraft.budget),
        personalization_enabled: profileDraft.personalization_enabled,
        favorite_cuisines: profileDraft.favorite_cuisines.split(',').map(x => x.trim()).filter(Boolean),
      }) })
      setProfile(data); setEditingProfile(false)
      setProfileDraft({ diet: data.diet, allergens: data.allergens.join(', '), city: data.city, budget: String(data.budget), personalization_enabled: data.personalization_enabled, favorite_cuisines: data.favorite_cuisines.join(', ') })
    } catch (err) { setError(err instanceof Error ? err.message : 'Could not save preferences') }
    finally { setProfileBusy(false) }
  }

  async function addAddress(e: React.FormEvent) {
    e.preventDefault(); if (!newAddress.trim() || !profile) return
    setProfileBusy(true); setError('')
    try {
      await api('/api/addresses', token, { method: 'POST', body: JSON.stringify({
        line: newAddress.trim(), city: profile.city, label: profile.addresses.length ? 'Delivery' : 'Home',
        is_default: profile.addresses.length === 0,
        lat: newAddressLat.trim() ? Number(newAddressLat) : null,
        lng: newAddressLng.trim() ? Number(newAddressLng) : null,
      }) })
      const data = await api('/api/auth/me', token); setProfile(data); setNewAddress(''); setNewAddressLat(''); setNewAddressLng('')
    } catch (err) { setError(err instanceof Error ? err.message : 'Could not save address') }
    finally { setProfileBusy(false) }
  }

  async function authenticate(e: React.FormEvent) {
    e.preventDefault(); setError(''); setBusy(true)
    try {
      const path = mode === 'signup' ? '/api/auth/signup' : '/api/auth/login'
      const body = mode === 'signup' ? { email, password, diet, allergens: allergens.split(',').map(x => x.trim()).filter(Boolean), city, budget: Number(budget) } : { email, password }
      const result = await fetch(`${API}${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      const data = await result.json()
      if (!result.ok) throw new Error(data.detail || 'Unable to sign in')
      localStorage.setItem('twiggy_token', data.token); setToken(data.token)
      if (mode === 'signup' && address.trim()) await api('/api/addresses', data.token, { method: 'POST', body: JSON.stringify({ line: address, city, is_default: true }) })
    } catch (err) { setError(err instanceof Error ? err.message : 'Unable to sign in') }
    finally { setBusy(false) }
  }

  async function send(text = draft) {
    if (!text.trim() || busy) return
    setDraft(''); setError(''); setBusy(true)
    setMessages(prev => [...prev, { role: 'user', text }, { role: 'assistant', text: '' }])
    try {
      const response = await fetch(`${API}/api/agent/chat/stream`, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` }, body: JSON.stringify({ message: text, conversation_id: conversationId || null }) })
      if (!response.ok || !response.body) throw new Error(`Genie could not respond (${response.status})`)
      const reader = response.body.getReader(); const decoder = new TextDecoder(); let buffer = ''; let trace: Trace[] = []; let fullText = ''
      while (true) {
        const { value, done } = await reader.read(); if (done) break
        buffer += decoder.decode(value, { stream: true })
        const events = buffer.split('\n\n'); buffer = events.pop() || ''
        for (const event of events) {
          const kind = event.match(/^event: (.+)$/m)?.[1]; const raw = event.match(/^data: (.+)$/m)?.[1]
          if (!kind || !raw) continue
          if (kind === 'token') { fullText += JSON.parse(raw); setMessages(prev => prev.map((m, i) => i === prev.length - 1 ? { ...m, text: fullText } : m)) }
          if (kind === 'tool') { trace.push(JSON.parse(raw)); setMessages(prev => prev.map((m, i) => i === prev.length - 1 ? { ...m, trace: [...trace] } : m)) }
          if (kind === 'done') { const doneInfo = JSON.parse(raw); setConversationId(doneInfo.conversation_id); setAwaitingConfirmation(doneInfo.awaiting_confirmation) }
        }
      }
      await refreshCart()
    } catch (err) { setError(err instanceof Error ? err.message : 'The request failed'); setMessages(prev => prev.map((m, i) => i === prev.length - 1 && !m.text ? { ...m, text: 'I lost the connection. Please try again.' } : m)) }
    finally { setBusy(false) }
  }

  function logout() { localStorage.removeItem('twiggy_token'); setToken(''); setProfile(null); setMessages([]); setConversationId(''); setCart(null) }

  if (!token || !profile) return <main className="auth-page"><section className="auth-visual"><div className="brand brand-light"><span className="brand-mark"><Sparkles size={19} /></span><span>Twiggy <b>Genie</b></span></div><div className="auth-story"><span className="eyebrow light">A little magic, a lot of dinner</span><h1>Good food,<br /><em>figured out.</em></h1><p>Tell your Genie what sounds good. It’ll find something that fits your taste, your table, and your budget.</p><div className="floating-plate"><Utensils size={24} /><span>Idli sambar</span><b>₹180</b></div></div><div className="auth-foot">Your preferences stay yours. Every order is confirmed by you.</div></section>
    <section className="auth-form-wrap"><form className="auth-card" onSubmit={authenticate}><span className="eyebrow">WELCOME TO THE TABLE</span><h2>{mode === 'signup' ? 'Make yourself at home.' : 'Welcome back.'}</h2><p className="muted">{mode === 'signup' ? 'Tell us a little about you to get started.' : 'Sign in to pick up where you left off.'}</p>
      <label>Email address<input type="email" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" /></label><label>Password<input type="password" required minLength={mode === 'signup' ? 10 : undefined} value={password} onChange={e => setPassword(e.target.value)} placeholder="At least 10 characters" /></label>
      {mode === 'signup' && <><div className="form-row"><label>Diet<select value={diet} onChange={e => setDiet(e.target.value)}><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">Non vegetarian</option></select></label><label>City<input value={city} onChange={e => setCity(e.target.value)} /></label></div><label>Allergies <span className="optional">comma separated</span><input value={allergens} onChange={e => setAllergens(e.target.value)} placeholder="Peanut, tree nut" /></label><div className="form-row"><label>Usual budget <span className="optional">₹</span><input type="number" min="1" value={budget} onChange={e => setBudget(e.target.value)} /></label><label>Delivery address <span className="optional">optional</span><input value={address} onChange={e => setAddress(e.target.value)} placeholder="Street and area" /></label></div></>}
      {error && <div className="error-message">{String(error)}</div>}<button className="primary wide" disabled={busy}>{busy ? 'One moment…' : mode === 'signup' ? 'Create account' : 'Sign in'} <ArrowUp size={17} className="button-arrow" /></button><p className="switch-auth">{mode === 'signup' ? 'Already have an account?' : 'New to Twiggy Genie?'} <button type="button" onClick={() => { setMode(mode === 'signup' ? 'login' : 'signup'); setError('') }}>{mode === 'signup' ? 'Sign in' : 'Create one'}</button></p>
    </form></section></main>

  return <div className="app-shell"><header className="topbar"><div className="brand"><span className="brand-mark"><Sparkles size={18} /></span><span>Twiggy <b>Genie</b></span></div><div className="header-center"><span className="online-dot" /> Your food, figured out</div><div className="header-user"><span className="avatar">{profile.email[0].toUpperCase()}</span><span className="user-name">{profile.email.split('@')[0]}</span><button className="icon-button" aria-label="Sign out" onClick={logout}><LogOut size={17} /></button></div></header>
    <main className="workspace"><section className="chat-column"><div className="page-heading"><div><span className="eyebrow">YOUR PERSONAL FOOD COMPANION</span><h1>What sounds good?</h1></div><div className="location-chip"><MapPin size={15} /> {profile.city}</div></div>
      <div className="chat-card"><div className="chat-scroll">{messages.length === 0 ? <div className="welcome"><div className="genie-orb"><Sparkles size={25} /></div><span className="eyebrow">HELLO, {profile.email.split('@')[0].toUpperCase()}</span><h2>What are we in the mood for?</h2><p>Tell me what you’re craving, and I’ll find something that works for you.</p><div className="suggestions"><button onClick={() => send('Find something spicy under ₹300')}>🌶️ Something spicy under ₹300</button><button onClick={() => send('I want a quick vegetarian lunch')}>🥗 A quick vegetarian lunch</button><button onClick={() => send('Find me something comforting')}>🍲 Something comforting</button></div></div> : messages.map((message, i) => <div key={i} className={`message-row ${message.role}`}><div className={`message-avatar ${message.role}`}>{message.role === 'assistant' ? <Sparkles size={15} /> : profile.email[0].toUpperCase()}</div><div className="message-content"><div className="message-bubble">{message.text || <span className="typing"><i /><i /><i /></span>}</div>{message.trace?.map((call, j) => <details key={j} className={`tool-trace ${call.is_error ? 'trace-error' : ''}`}><summary><span className="trace-pip" /> {call.name.replaceAll('_', ' ')} <span className="trace-status">{call.is_error ? 'Needs attention' : 'Done'}</span></summary><div className="trace-body"><b>Input</b><pre>{JSON.stringify(call.arguments, null, 2)}</pre><b>Result</b><pre>{typeof call.result === 'string' ? call.result : JSON.stringify(call.result, null, 2)}</pre></div></details>)}</div></div>)}<div ref={tail} /></div>
      <form className="composer" onSubmit={e => { e.preventDefault(); send() }}><div className="composer-icon"><MessageCircle size={17} /></div><input value={draft} onChange={e => setDraft(e.target.value)} placeholder="Tell Genie what you’re craving…" disabled={busy} /><span className="composer-hint">Enter ↵</span><button className="send-button" disabled={busy || !draft.trim()} aria-label="Send message">{busy ? <span className="spinner" /> : <ArrowUp size={19} />}</button></form></div>
      {error && <div className="inline-error"><CircleHelp size={15} /> {String(error)} <button onClick={() => setError('')}><X size={14} /></button></div>}
      <div className="safety-note"><ShieldCheck size={15} /> Your food preferences and allergies are checked before anything reaches your cart.</div></section>

      <aside className="side-column"><section className="side-card profile-card"><div className="side-title"><div><span className="section-icon mint"><Leaf size={16} /></span><h3>Your preferences</h3></div><button className="text-action" onClick={() => setEditingProfile(!editingProfile)}>{editingProfile ? 'Close' : 'Edit'}</button></div>{editingProfile ? <form className="profile-settings" onSubmit={saveProfile}><label>Diet<select value={profileDraft.diet} onChange={e => setProfileDraft({ ...profileDraft, diet: e.target.value })}><option value="veg">Vegetarian</option><option value="nonveg">Non vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option></select></label><label>Allergies<input value={profileDraft.allergens} onChange={e => setProfileDraft({ ...profileDraft, allergens: e.target.value })} placeholder="Comma separated" /></label><label>City<input required value={profileDraft.city} onChange={e => setProfileDraft({ ...profileDraft, city: e.target.value })} /></label><label>Budget per order (₹)<input type="number" min="1" max="100000" required value={profileDraft.budget} onChange={e => setProfileDraft({ ...profileDraft, budget: e.target.value })} /></label><label className="memory-consent"><input type="checkbox" checked={profileDraft.personalization_enabled} onChange={e => setProfileDraft({ ...profileDraft, personalization_enabled: e.target.checked })} /> Remember my cuisine favorites</label>{profileDraft.personalization_enabled && <label>Favorite cuisines<input value={profileDraft.favorite_cuisines} onChange={e => setProfileDraft({ ...profileDraft, favorite_cuisines: e.target.value })} placeholder="Indian, Italian" /></label>}<button className="primary wide" disabled={profileBusy}>{profileBusy ? 'Saving…' : 'Save preferences'}</button></form> : <><div className="preference-tags"><span>{profile.diet === 'nonveg' ? 'Non vegetarian' : profile.diet === 'eggetarian' ? 'Eggetarian' : profile.diet === 'jain' ? 'Jain' : 'Vegetarian'}</span>{profile.allergens.map(a => <span className="allergen" key={a}>No {a}</span>)}</div><div className="profile-budget"><span>Budget per order</span><b>₹{profile.budget}</b></div>{profile.personalization_enabled && profile.favorite_cuisines.length > 0 && <p className="muted">Favorites: {profile.favorite_cuisines.join(', ')}</p>}</>}<div className="address-list"><b>Delivery addresses</b>{profile.addresses.map(a => <div key={a.id}><MapPin size={12} /><span>{a.line}, {a.city}{a.is_default ? ' · Default' : ''}</span></div>)}<form className="address-add" onSubmit={addAddress}><input aria-label="New delivery address" value={newAddress} onChange={e => setNewAddress(e.target.value)} placeholder="Add a delivery address" /><input type="number" step="any" min="-90" max="90" value={newAddressLat} onChange={e => setNewAddressLat(e.target.value)} placeholder="Latitude (optional)" /><input type="number" step="any" min="-180" max="180" value={newAddressLng} onChange={e => setNewAddressLng(e.target.value)} placeholder="Longitude (optional)" /><button disabled={profileBusy || !newAddress.trim()} aria-label="Save address">Add</button></form></div></section>

      <section className="side-card cart-card"><div className="side-title"><div><span className="section-icon peach"><ShoppingBag size={16} /></span><h3>Your cart</h3></div><span className="item-count">{cart?.items.length || 0} {cart?.items.length === 1 ? 'item' : 'items'}</span></div>{!cart?.items.length ? <div className="empty-cart"><div className="empty-cart-icon"><ShoppingBag size={19} /></div><b>A little room for something good</b><p>Your picks will show up here.</p></div> : <><div className="cart-lines">{cart.items.map((item, i) => <div className="cart-line" key={`${item.dish_id}-${i}`}><div className="food-thumb">{i % 2 ? '🥣' : '🍛'}</div><div className="cart-item-info"><b>{item.name}</b><span>Qty {item.quantity} · ₹{item.unit_price} each</span></div><strong>₹{item.line_total}</strong></div>)}</div><div className="cart-total"><span>Total</span><b>₹{cart.total}</b></div><div className={`budget-meter ${cart.within_budget ? '' : 'over'}`}><div><span>{cart.within_budget ? 'Within your budget' : 'Over your budget'}</span><span>₹{Math.max(0, cart.budget - cart.total)} left</span></div><div className="meter-track"><i style={{ width: `${Math.min(100, cart.total / cart.budget * 100)}%` }} /></div></div><button className="primary wide preview-button" onClick={() => send('preview my cart')} disabled={busy}><ShieldCheck size={16} /> Review order</button></>}
      {awaitingConfirmation && <div className="confirm-nudge"><BadgeCheck size={15} /> Review the preview above, then reply <b>confirm</b> to place your order.</div>}</section>

      <section className="side-card address-card"><div className="side-title"><div><span className="section-icon lavender"><MapPin size={16} /></span><h3>Delivery Address</h3></div></div>{profile?.addresses?.length ? <><div className="address-list">{profile.addresses.map((addr: any) => <div className="address-item" key={addr.id}><label><input type="radio" checked={selectedAddressId === addr.id} onChange={() => setCartAddress(addr.id)} /><span>{addr.label}</span> <span className="address-line">{addr.line}, {addr.city}</span>{addr.lat != null && addr.lng != null && <span className="address-coords"> • coordinates set</span>}</label></div>)}</div><p className="address-hint">Select a delivery address so Genie can estimate total delivery time (prep + travel). Addresses without coordinates estimate prep time only.</p></> : <div className="empty-address"><p>No saved addresses yet. Add one in your profile settings.</p></div>}</section>

      <section className="side-card orders-card"><div className="side-title"><div><span className="section-icon lavender"><Clock3 size={16} /></span><h3>Recent orders</h3></div></div>{orders.length ? orders.slice(0, 3).map(order => <div className="order-row" key={order.order_id}><div><b>{order.items?.map((x: any) => x.name).join(', ') || 'Twiggy order'}</b><span>{order.order_id.slice(0, 10)} · ₹{order.total}</span><div className="order-actions"><button onClick={() => send(`Track my order ${order.order_id}`)} disabled={busy}>Track</button>{['PLACED', 'ACCEPTED'].includes(order.status) && <button onClick={() => send(`Cancel my order ${order.order_id}`)} disabled={busy}>Cancel</button>}</div></div><span className={`status-pill ${order.status.toLowerCase()}`}>{order.status.replaceAll('_', ' ')}</span></div>) : <div className="orders-empty"><Clock3 size={16} /> Your placed orders will appear here.</div>}</section>
      <div className="trust-card"><span><ShieldCheck size={17} /></span><div><b>Thoughtful by default</b><p>We check your allergies, diet and budget on every order.</p></div></div>
      <button className="new-chat" onClick={() => { setMessages([]); setConversationId(''); setAwaitingConfirmation(false) }}><Plus size={16} /> Start a new conversation</button>
      <div className="footer-caption"><Utensils size={13} /> Made for good meals and better evenings</div></aside></main></div>
}
