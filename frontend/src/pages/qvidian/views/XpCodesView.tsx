/**
 * Merge codes d'expérience (XPINDUS / XPSDG) : 1. référentiel de l'équipe (deux classeurs gardés sur le poste),
 * 2. valeur de chaque code dans Qvidian, écrite par l'API avec le mot de passe d'équipe, 3. propositions sur les
 * textes (années en dur, mauvais type), prévisualisées puis écrites texte par texte. Rien n'est écrit sans choix
 * explicite (merlin/qvidian/xpcodes.py).
 */
import { useEffect, useMemo, useState } from 'react'
import { Eye, Save, ShieldCheck } from 'lucide-react'
import { Button } from '../../../components/ui/Button'
import { Switch, TextInput } from '../../../components/ui/Field'
import { ErrorState, Loading } from '../../../components/ui/States'
import { useToast } from '../../../components/ui/Toast'
import { texts } from '../../../content/texts'
import { api, ApiError } from '../../../lib/api'
import type { QvidianPlan, XpCodeRow, XpState, XpTextProposal, XpValuesResult } from '../../../lib/types'

const X = texts.qviapi.xp
const TONE: Record<string, string> = { update: 'bg-sun-400', create: 'bg-magic-400', ref: 'bg-bubble-400', orphan: 'bg-card-3', ok: 'bg-mint-400' }
const card = 'rounded-[var(--radius-card)] border border-line bg-card p-5'

function Password({ value, onChange, enabled }: { value: string; onChange: (v: string) => void; enabled: boolean }) {
  if (!enabled) return <p role="note" className="text-sm font-semibold text-warning">{X.noPassword}</p>
  return (
    <label className="flex flex-col gap-1 text-sm font-semibold">{X.password}
      <TextInput type="password" autoComplete="off" value={value} onChange={(e) => onChange(e.target.value)} className="w-64" />
    </label>
  )
}

function TextCard({ id, items, password, setPassword, writeEnabled }: {
  id: number; items: XpTextProposal[]; password: string; setPassword: (v: string) => void; writeEnabled: boolean
}) {
  const toast = useToast()
  const [picked, setPicked] = useState<Set<string>>(() => new Set(items.filter((p) => p.fix && p.confidence === 'sûr').map((p) => p.key)))
  const [plan, setPlan] = useState<(QvidianPlan & { missed: number }) | null>(null)
  const [force, setForce] = useState(false)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const fail = (e: unknown) => toast('error', e instanceof ApiError ? e.message : texts.errors.generic, e instanceof ApiError ? e.hint : undefined)
  const toggle = (key: string) => { const next = new Set(picked); if (next.has(key)) next.delete(key); else next.add(key); setPicked(next); setPlan(null) }
  const preview = async () => { setBusy(true); try { setPlan(await api.qvidian.xpTextPlan(id, [...picked])) } catch (e) { fail(e) } finally { setBusy(false) } }
  const apply = async () => {
    if (!plan) return
    setBusy(true)
    try {
      const r = await api.qvidian.apply(plan.id, password, force)
      if (r.written) { setDone(true); setPlan(null) } else toast('error', r.results[0]?.error || texts.errors.generic)
    } catch (e) { fail(e) } finally { setBusy(false) }
  }
  const first = items[0]
  return (
    <article className="rounded-md border border-line p-4">
      <p className="font-semibold">#{id} · {first.title}</p>
      <p className="text-xs text-fg-3">{first.folder} · {X.uses(first.uses)}</p>
      {!first.inline && <p className="mt-1 text-xs font-semibold text-warning">{X.fileContent}</p>}
      <ul className="mt-2 flex flex-col gap-2">
        {items.map((p) => (
          <li key={p.key} className="flex items-start gap-3 text-sm">
            <input type="checkbox" className="mt-1 size-4" disabled={!p.fix || done} checked={picked.has(p.key)} onChange={() => toggle(p.key)}
              aria-label={`${p.kind} — ${p.person}`} />
            <div className="min-w-0">
              <p><span className="font-semibold">{p.kind}</span>{p.person ? ` · ${p.person}` : ''} <span className="rounded-full border border-line px-2 text-xs">{p.fix ? p.confidence : X.manual}</span></p>
              <p className="break-words text-xs text-fg-2">{p.before}</p>
              {p.after && <p className="break-words text-xs text-success">→ {p.after}</p>}
            </div>
          </li>
        ))}
      </ul>
      {done ? <p role="status" className="mt-3 text-sm font-semibold text-success">{X.textDone}</p> : (
        <div className="mt-3 flex flex-col gap-3">
          <div><Button size="sm" icon={<Eye size={14} />} disabled={busy || picked.size === 0} onClick={preview}>{X.preview}</Button></div>
          {plan && (
            <div className="flex flex-col gap-3 rounded-md border border-line bg-card-2 p-3">
              {plan.missed > 0 && <p className="text-sm font-semibold text-warning">{X.missed(plan.missed)}</p>}
              {plan.items.map((it) => (
                <div key={it.id} className="grid gap-2 text-xs md:grid-cols-2">
                  <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded border border-line bg-field p-2">{it.before}</pre>
                  <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded border border-line bg-field p-2">{it.after}</pre>
                  {it.warnings.length > 0 && <p className="font-semibold text-warning md:col-span-2">{it.warnings.join(' · ')}</p>}
                </div>
              ))}
              <Password value={password} onChange={setPassword} enabled={writeEnabled} />
              {plan.warnings > 0 && <Switch checked={force} onChange={setForce} label={X.force} />}
              <div><Button size="sm" variant="danger" icon={<ShieldCheck size={14} />} disabled={busy || !password || !writeEnabled} onClick={apply}>{X.applyText}</Button></div>
            </div>
          )}
        </div>
      )}
    </article>
  )
}

export function XpCodesView() {
  const toast = useToast()
  const [state, setState] = useState<XpState | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [codesFile, setCodesFile] = useState<File | null>(null)
  const [yearsFile, setYearsFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [showOk, setShowOk] = useState(false)
  const [picked, setPicked] = useState<Set<number>>(new Set())
  const [password, setPassword] = useState('')
  const [result, setResult] = useState<XpValuesResult | null>(null)
  const [onlySure, setOnlySure] = useState(false)
  const [shown, setShown] = useState(15)

  const fail = (e: unknown) => toast('error', e instanceof ApiError ? e.message : texts.errors.generic, e instanceof ApiError ? e.hint : undefined)
  const load = () => api.qvidian.xp().then(setState).catch((e) => setError(e instanceof ApiError ? e : new ApiError(String(e))))
  useEffect(() => { void load() }, [])

  const saveRef = async () => {
    setBusy(true)
    try { setState(await api.qvidian.xpReferential(codesFile, yearsFile)); setCodesFile(null); setYearsFile(null); setPicked(new Set()) } catch (e) { fail(e) } finally { setBusy(false) }
  }
  const writeValues = async () => {
    setBusy(true)
    try { const r = await api.qvidian.xpValues([...picked], password); setResult(r); setPicked(new Set()); await load() } catch (e) { fail(e) } finally { setBusy(false) }
  }

  const counts = useMemo(() => {
    const c: Record<string, number> = { update: 0, create: 0, ref: 0, orphan: 0, ok: 0 }
    state?.codes.forEach((r) => { c[r.status] += 1 })
    return c
  }, [state])
  const rows = useMemo(() => (state?.codes ?? []).filter((r) => showOk || r.status !== 'ok'), [state, showOk])
  const updatable = useMemo(() => (state?.codes ?? []).filter((r): r is XpCodeRow & { id: number } => r.status === 'update' && r.id !== null && !!r.expected), [state])
  const groups = useMemo(() => {
    const map = new Map<number, XpTextProposal[]>()
    for (const p of state?.texts ?? []) {
      if (onlySure && p.confidence !== 'sûr') continue
      map.set(p.id, [...(map.get(p.id) ?? []), p])
    }
    return [...map.entries()]
  }, [state, onlySure])

  if (error) return <ErrorState error={error} />
  if (!state) return <Loading />
  const hasRef = state.people > 0
  return (
    <div className="flex flex-col gap-5">
      <header data-enter>
        <h1 className="text-2xl font-semibold">{X.title}</h1>
        <p className="mt-2 max-w-3xl text-sm font-semibold text-fg-2">{X.lead}</p>
      </header>

      <section data-enter className={`${card} flex flex-col gap-3`}>
        <h2 className="text-lg">{X.step1}</h2>
        <p className="text-sm text-fg-2">{X.step1Lead}</p>
        <label className="flex flex-col gap-1 text-sm font-semibold">{X.codesFile}
          <input type="file" accept=".xlsx,.xlsm" onChange={(e) => setCodesFile(e.target.files?.[0] ?? null)} className="text-sm font-normal" />
          {state.files.codes && <span className="text-xs font-normal text-fg-3">{X.current(state.files.codes)}</span>}
        </label>
        <label className="flex flex-col gap-1 text-sm font-semibold">{X.yearsFile}
          <input type="file" accept=".xlsx,.xlsm" onChange={(e) => setYearsFile(e.target.files?.[0] ?? null)} className="text-sm font-normal" />
          {state.files.annees && <span className="text-xs font-normal text-fg-3">{X.current(state.files.annees)}</span>}
        </label>
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" icon={<Save size={16} />} disabled={busy || (!codesFile && !yearsFile)} onClick={saveRef}>{X.save}</Button>
          {hasRef && <span className="text-sm font-semibold">{X.people(state.people)}</span>}
        </div>
        {state.gaps.length > 0 && (
          <details className="rounded-md border border-line p-3">
            <summary className="cursor-pointer text-sm font-semibold text-warning">{X.gaps(state.gaps.length)}</summary>
            <ul className="mt-2 flex flex-col gap-1 text-sm">{state.gaps.map((g) => <li key={`${g.name}-${g.kind}`}><span className="font-semibold">{g.name}</span> · {g.kind}{g.detail ? ` (${g.detail})` : ''}</li>)}</ul>
          </details>
        )}
      </section>

      <section data-enter className={`${card} flex flex-col gap-3`}>
        <h2 className="text-lg">{X.step2}</h2>
        <p className="text-sm text-fg-2">{X.step2Lead}</p>
        {!hasRef ? <p className="text-sm font-semibold">{X.needRef}</p> : state.codes_error ? <p role="alert" className="text-sm font-semibold text-danger">{state.codes_error}</p> : (
          <>
            <div className="flex flex-wrap items-center gap-2 text-xs font-semibold">
              {(['update', 'create', 'ref', 'orphan', 'ok'] as const).map((k) => (
                <span key={k} className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-0.5"><span className={`size-2 rounded-full ${TONE[k]}`} aria-hidden="true" />{counts[k]} {X.counts[k]}</span>
              ))}
              <label className="ml-auto inline-flex items-center gap-2"><input type="checkbox" className="size-4" checked={showOk} onChange={(e) => setShowOk(e.target.checked)} />{X.showOk}</label>
            </div>
            {counts.create > 0 && <p className="text-xs text-fg-2">{X.createHelp}</p>}
            {rows.length === 0 ? <p className="text-sm font-semibold">{X.none}</p> : (
              <div className="max-h-[28rem] overflow-auto rounded-md border border-line" data-lenis-prevent>
                <table className="w-full text-left text-sm">
                  <thead className="sticky top-0 bg-card-2 text-xs">
                    <tr>
                      <th className="p-2"><input type="checkbox" className="size-4" aria-label={X.selectAll} checked={updatable.length > 0 && picked.size === updatable.length}
                        onChange={(e) => setPicked(e.target.checked ? new Set(updatable.map((r) => r.id)) : new Set())} /></th>
                      <th className="p-2">{X.cols.person}</th><th className="p-2">{X.cols.code}</th><th className="p-2">{X.cols.current}</th>
                      <th className="p-2">{X.cols.expected}</th><th className="p-2">{X.cols.state}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={`${r.code}-${r.person}-${r.kind}`} className="border-t border-line">
                        <td className="p-2">{r.status === 'update' && r.id !== null && r.expected && (
                          <input type="checkbox" className="size-4" aria-label={r.code} checked={picked.has(r.id)}
                            onChange={() => { const next = new Set(picked); if (next.has(r.id as number)) next.delete(r.id as number); else next.add(r.id as number); setPicked(next) }} />
                        )}</td>
                        <td className="p-2">{r.person || '—'}<span className="block text-xs text-fg-3">{r.kind}</span></td>
                        <td className="p-2 font-mono text-xs">{r.code || '—'}</td>
                        <td className="qv-meter p-2">{r.current.join(', ') || '—'}</td>
                        <td className="qv-meter p-2 font-semibold">{r.expected || '—'}</td>
                        <td className="p-2"><span className="inline-flex items-center gap-1.5"><span className={`size-2 shrink-0 rounded-full ${TONE[r.status]}`} aria-hidden="true" />{r.label}</span>
                          {r.note && <span className="block text-xs text-fg-3">{r.note}</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {updatable.length > 0 && (
              <div className="flex flex-col gap-3 rounded-md border border-line bg-card-2 p-3">
                <p className="text-xs text-fg-2">{X.firstTry}</p>
                <Password value={password} onChange={setPassword} enabled={state.write_enabled} />
                <div><Button variant="danger" icon={<ShieldCheck size={16} />} disabled={busy || picked.size === 0 || !password || !state.write_enabled} onClick={writeValues}>{X.write(picked.size)}</Button></div>
              </div>
            )}
            {result && (
              <div role="status" className="rounded-md border border-line p-3 text-sm">
                <p className="font-semibold">{X.written(result.written, result.failed)}</p>
                <ul className="mt-1 flex flex-col gap-0.5 text-xs">{result.results.map((r) => (
                  <li key={r.id} className={r.ok ? '' : 'text-danger'}>{r.code ?? r.id} : {(r.before ?? []).join(', ') || '—'} → {(r.after ?? []).join(', ') || '—'}{r.error ? ` · ${r.error}` : ''}</li>
                ))}</ul>
              </div>
            )}
          </>
        )}
      </section>

      <section data-enter className={`${card} flex flex-col gap-3`}>
        <h2 className="text-lg">{X.step3}</h2>
        <p className="text-sm text-fg-2">{X.step3Lead}</p>
        {!hasRef ? <p className="text-sm font-semibold">{X.needRef}</p> : (
          <>
            <div className="flex flex-wrap items-center gap-3 text-sm font-semibold">
              <span>{X.textCounts(groups.length, groups.reduce((n, [, items]) => n + items.length, 0))}</span>
              <label className="ml-auto inline-flex items-center gap-2 text-xs"><input type="checkbox" className="size-4" checked={onlySure} onChange={(e) => setOnlySure(e.target.checked)} />{X.onlySure}</label>
            </div>
            {groups.length === 0 && <p className="text-sm font-semibold">{X.none}</p>}
            {groups.slice(0, shown).map(([id, items]) => (
              <TextCard key={`${id}-${onlySure}`} id={id} items={items} password={password} setPassword={setPassword} writeEnabled={state.write_enabled} />
            ))}
            {groups.length > shown && <div><Button size="sm" onClick={() => setShown(shown + 15)}>{X.more}</Button></div>}
          </>
        )}
      </section>
    </div>
  )
}
