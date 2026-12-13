import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BrainCircuit, Check, X } from 'lucide-react'
import { api } from '../../lib/api'
import { dateTime } from '../../lib/format'
import { useToast } from '../../lib/toast'
import { beatsBaseline, formatMetric, METRIC_LABEL, MODEL_LABEL, type ModelVersion } from '../../lib/predictions'
import { Badge, HonestyLabel } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'

const STAGE_TONE = { production: 'success', candidate: 'warning', archived: 'neutral' } as const

/** Trained models with their measured test metrics next to the naive baseline they had to beat. */
export function ModelsPage() {
  const toast = useToast()
  const queryClient = useQueryClient()
  const models = useQuery({ queryKey: ['predictions', 'models'], queryFn: () => api.get<ModelVersion[]>('/predictions/models') })
  const rescore = useMutation({
    mutationFn: () => api.post<{ model_state: string; scored: number }>('/predictions/sla-risk/rescore'),
    onSuccess: (r) => {
      if (r.model_state === 'not_trained') toast.failure('No SLA model is trained yet.')
      else toast.success(`Scored ${r.scored} open tickets.`)
      void queryClient.invalidateQueries({ queryKey: ['tickets'] })
      void queryClient.invalidateQueries({ queryKey: ['predictions'] })
    },
    onError: toast.error,
  })

  if (models.isPending) return <LoadingBlock rows={6} />
  if (models.isError) return <ErrorState error={models.error} onRetry={() => void models.refetch()} />
  const live = models.data.filter((m) => m.stage === 'production')
  const older = models.data.filter((m) => m.stage !== 'production')

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-3xl text-sm text-text-muted">
          Models are trained on <strong>synthetic</strong> tickets with a time-based split (oldest 80% to train, newest 20% to test). A model goes to production only if it beats a
          naive baseline on the test set. Open tickets are re-scored every 5 minutes. Train with <code className="rounded bg-surface-2 px-1">make train</code>.
        </p>
        <div className="flex items-center gap-2">
          <HonestyLabel kind="synthetic" />
          <Button variant="secondary" size="sm" disabled={rescore.isPending} onClick={() => rescore.mutate()}>
            {rescore.isPending ? 'Scoring…' : 'Re-score open tickets now'}
          </Button>
        </div>
      </div>
      {live.length === 0 ? (
        <Card className="rounded-panel">
          <EmptyState title="No trained model in production">
            Run <code>make train</code> (or <code>docker compose --profile ml run --rm train</code>). Until then, triage uses the LLM only and tickets show no breach-risk score.
          </EmptyState>
        </Card>
      ) : (
        <div className="grid gap-5 xl:grid-cols-2">
          {live.map((m) => (
            <ModelCard key={`${m.name}-${m.version}`} m={m} />
          ))}
        </div>
      )}
      {older.length > 0 && (
        <Card className="rounded-panel">
          <h2 className="mb-3 font-semibold">Other versions</h2>
          <ul className="divide-y divide-border text-sm">
            {older.map((m) => (
              <li key={`${m.name}-${m.version}`} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>
                  {MODEL_LABEL[m.name] ?? m.name} v{m.version}
                </span>
                <span className="flex items-center gap-2 text-xs text-text-muted">
                  {dateTime(m.trained_at)} <Badge tone={STAGE_TONE[m.stage]}>{m.stage}</Badge>
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  )
}

function ModelCard({ m }: { m: ModelVersion }) {
  const keys = Object.keys(m.metrics)
  return (
    <Card className="space-y-3 rounded-panel">
      <div className="flex items-start justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <BrainCircuit aria-hidden className="size-5 text-ai-soft" /> {MODEL_LABEL[m.name] ?? m.name}
        </h2>
        <Badge tone={STAGE_TONE[m.stage]}>v{m.version} · {m.stage}</Badge>
      </div>
      <p className="text-xs text-text-muted">
        {m.training_data} · trained {dateTime(m.trained_at)} · {m.tracked_in_mlflow ? 'tracked in MLflow' : 'not tracked in MLflow'}
      </p>
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-text-muted">
          <tr className="border-b border-border">
            <th scope="col" className="py-1.5 pr-3 font-medium">Metric (test set)</th>
            <th scope="col" className="py-1.5 pr-3 text-right font-medium">Model</th>
            <th scope="col" className="py-1.5 pr-3 text-right font-medium">Baseline</th>
            <th scope="col" className="py-1.5 font-medium">
              <span className="sr-only">Beats baseline</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {keys.map((k) => {
            const better = beatsBaseline(k, m.metrics[k], m.baseline_metrics[k])
            return (
              <tr key={k} className="border-b border-border/60 last:border-0">
                <td className="py-1.5 pr-3">{METRIC_LABEL[k] ?? k}</td>
                <td className="py-1.5 pr-3 text-right font-mono">{formatMetric(m.metrics[k])}</td>
                <td className="py-1.5 pr-3 text-right font-mono text-text-muted">{k in m.baseline_metrics ? formatMetric(m.baseline_metrics[k]) : ''}</td>
                <td className="py-1.5">
                  {better === true && <Check aria-label="Better than baseline" className="size-4 text-success" />}
                  {better === false && <X aria-label="Worse than baseline" className="size-4 text-danger" />}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {m.name === 'ticket_classifier' && (
        <p className="text-xs text-text-muted">
          Synthetic ticket text comes from templates, so subcategory scores are far higher than real tickets would give. Priority is the honest signal here.
        </p>
      )}
      {m.name === 'sla_breach' && (
        <p className="text-xs text-text-muted">
          The baseline uses each priority&apos;s historical breach rate. Tickets at or above the alert threshold are labelled at risk; precision and recall at that threshold are shown above.
        </p>
      )}
    </Card>
  )
}
