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
import type { QvidianPlan, XpCodeRow, XpPlan, XpPlanRow, XpState, XpValuesResult } from '../../../lib/types'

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

const PLAN_TONE: Record<string, string> = { ok: 'bg-mint-400', done: 'bg-card-3', missing: 'bg-bubble-400', ambiguous: 'bg-bubble-400', unknown: 'bg-bubble-400', skipped: 'bg-card-3', same: 'bg-card-3' }

/** Étape 3 : le plan de modifications (fichier standard), confronté aux textes actuels puis écrit texte par texte. */
function PlanSection({ password, setPassword }: { password: string; setPassword: (v: string) => void }) {
  const toast = useToast()
  const [plan, setPlan] = useState<XpPlan | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [picked, setPicked] = useState<Set<number>>(new Set())
  const [force, setForce] = useState(false)
  const [showAll, setShowAll] = useState(false)
  const [previews, setPreviews] = useState<Record<number, (QvidianPlan & { missed: number }) | undefined>>({})
  const [done, setDone] = useState<{ written: number; failed: number; results: { id: number; ok: boolean; error: string }[] } | null>(null)
  const fail = (e: unknown) => toast('error', e instanceof ApiError ? e.message : texts.errors.generic, e instanceof ApiError ? e.hint : undefined)
  const load = () => api.qvidian.xpPlan().then(setPlan).catch(fail)
  useEffect(() => { void load() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const upload = async () => {
    if (!file) return
    setBusy(true)
    try { setPlan(await api.qvidian.xpPlanUpload(file)); setFile(null); setPicked(new Set()); setPreviews({}); setDone(null) } catch (e) { fail(e) } finally { setBusy(false) }
  }
  const preview = async (id: number) => { try { const p = await api.qvidian.xpPlanPreview(id); setPreviews((x) => ({ ...x, [id]: p })) } catch (e) { fail(e) } }
  const write = async () => {
    setBusy(true)
    try { const r = await api.qvidian.xpPlanApply([...picked], password, force); setDone(r); setPicked(new Set()); await load() } catch (e) { fail(e) } finally { setBusy(false) }
  }

  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    plan?.rows.forEach((r) => { c[r.status] = (c[r.status] ?? 0) + 1 })
    return c
  }, [plan])
  const groups = useMemo(() => {
    const map = new Map<number, XpPlanRow[]>()
    for (const r of plan?.rows ?? []) {
      if (!showAll && (r.status === 'done' || r.status === 'skipped' || r.status === 'same')) continue
      map.set(r.id, [...(map.get(r.id) ?? []), r])
    }
    return [...map.entries()].sort((a, b) => b[1][0].uses - a[1][0].uses)
  }, [plan, showAll])
  const ready = useMemo(() => groups.filter(([, rows]) => rows.some((r) => r.status === 'ok')).map(([id]) => id), [groups])

  return (
    <section data-enter className={`${card} flex flex-col gap-3`}>
      <h2 className="text-lg">{X.step3}</h2>
      <p className="text-sm text-fg-2">{X.step3Lead}</p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-sm font-semibold">{X.planFile}
          <input type="file" accept=".xlsx,.xlsm" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-sm font-normal" />
          {plan?.file && <span className="text-xs font-normal text-fg-3">{X.current(plan.file)}</span>}
        </label>
        <Button variant="primary" icon={<Save size={16} />} disabled={busy || !file} onClick={upload}>{X.planUpload}</Button>
        <a href={api.qvidian.xpPlanTemplateUrl} className="text-sm font-semibold underline">{X.planTemplate}</a>
      </div>
      {!plan ? <Loading compact /> : plan.rows.length === 0 ? <p className="text-sm font-semibold">{X.planNone}</p> : (
        <>
          <div className="flex flex-wrap items-center gap-2 text-xs font-semibold">
            {Object.entries(counts).map(([k, n]) => (
              <span key={k} className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-0.5"><span className={`size-2 rounded-full ${PLAN_TONE[k]}`} aria-hidden="true" />{n} {X.planCounts[k] ?? k}</span>
            ))}
            <label className="ml-auto inline-flex items-center gap-2"><input type="checkbox" className="size-4" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />{X.showAll}</label>
          </div>
          {ready.length > 0 && (
            <label className="inline-flex items-center gap-2 text-sm font-semibold">
              <input type="checkbox" className="size-4" checked={picked.size === ready.length} onChange={(e) => setPicked(e.target.checked ? new Set(ready) : new Set())} />
              {X.planPick} · {X.planTexts(ready.length)}
            </label>
          )}
          <div className="flex max-h-[40rem] flex-col gap-3 overflow-auto" data-lenis-prevent>
            {groups.map(([id, rows]) => {
              const canWrite = rows.some((r) => r.status === 'ok')
              const shownPreview = previews[id]
              return (
                <article key={id} className="rounded-md border border-line p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    {canWrite && <input type="checkbox" className="size-4" aria-label={`#${id}`} checked={picked.has(id)}
                      onChange={() => { const next = new Set(picked); if (next.has(id)) next.delete(id); else next.add(id); setPicked(next) }} />}
                    <p className="min-w-0 flex-1 font-semibold">#{id} · {rows[0].title}</p>
                    <span className="text-xs text-fg-3">{X.uses(rows[0].uses)}{rows[0].inline ? '' : ` · ${X.fileContent}`}</span>
                    {canWrite && <Button size="sm" icon={<Eye size={14} />} onClick={() => preview(id)}>{X.preview}</Button>}
                  </div>
                  <ul className="mt-2 flex flex-col gap-2">
                    {rows.map((r) => (
                      <li key={r.row} className="text-xs">
                        <p className="break-words text-fg-2">{r.find}</p>
                        <p className="break-words text-success">→ {r.replace}</p>
                        <p className="mt-0.5 inline-flex flex-wrap items-center gap-1.5 font-semibold"><span className={`size-2 rounded-full ${PLAN_TONE[r.status]}`} aria-hidden="true" />{r.label}
                          {r.note && <span className="font-normal text-warning">· {r.note}</span>}{r.reason && <span className="font-normal text-fg-3">· {r.reason}</span>}</p>
                      </li>
                    ))}
                  </ul>
                  {shownPreview && (
                    <div className="mt-2 grid gap-2 text-xs md:grid-cols-2">
                      {shownPreview.missed > 0 && <p className="font-semibold text-warning md:col-span-2">{X.missed(shownPreview.missed)}</p>}
                      <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded border border-line bg-field p-2">{shownPreview.items[0]?.before}</pre>
                      <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded border border-line bg-field p-2">{shownPreview.items[0]?.after}</pre>
                      {shownPreview.items[0]?.warnings.length > 0 && <p className="font-semibold text-warning md:col-span-2">{shownPreview.items[0].warnings.join(' · ')}</p>}
                    </div>
                  )}
                </article>
              )
            })}
          </div>
          {ready.length > 0 && (
            <div className="flex flex-col gap-3 rounded-md border border-line bg-card-2 p-3">
              <p className="text-xs text-fg-2">{X.planFirst}</p>
              <Password value={password} onChange={setPassword} enabled={plan.write_enabled} />
              <Switch checked={force} onChange={setForce} label={X.force} />
              <div><Button variant="danger" icon={<ShieldCheck size={16} />} disabled={busy || picked.size === 0 || !password || !plan.write_enabled} onClick={write}>{X.planWrite(picked.size)}</Button></div>
            </div>
          )}
          {done && (
            <div role="status" className="rounded-md border border-line p-3 text-sm">
              <p className="font-semibold">{X.planDone(done.written, done.failed)}</p>
              <ul className="mt-1 text-xs">{done.results.filter((r) => !r.ok).map((r) => <li key={r.id} className="text-danger">#{r.id} : {r.error}</li>)}</ul>
            </div>
          )}
        </>
      )}
    </section>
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

      <PlanSection password={password} setPassword={setPassword} />
    </div>
  )
}
