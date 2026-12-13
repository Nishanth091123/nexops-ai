/** Trained ML models and SLA-breach predictions (types mirror docs/api/openapi.yaml). */
import type { SlaFeature, TicketSummary } from './types'

export interface ModelVersion {
  name: string
  version: number
  stage: 'candidate' | 'production' | 'archived'
  metrics: Record<string, number | string>
  baseline_metrics: Record<string, number | string>
  training_data: string
  trained_at: string
  tracked_in_mlflow: boolean
}
export interface SlaRiskItem { ticket: TicketSummary; score: number; label: 'at_risk' | 'ok'; top_features: SlaFeature[]; scored_at: string }
export interface SlaRiskList { model_state: 'ready' | 'not_trained'; model: ModelVersion | null; threshold: number | null; items: SlaRiskItem[] }

export const MODEL_LABEL: Record<string, string> = {
  ticket_classifier: 'Ticket classifier (TF-IDF + logistic regression)',
  sla_breach: 'SLA-breach risk (XGBoost)',
}

/** Metrics where a lower value is better. */
const LOWER_IS_BETTER = new Set(['brier'])

export const METRIC_LABEL: Record<string, string> = {
  subcategory_accuracy: 'Subcategory accuracy',
  subcategory_macro_f1: 'Subcategory macro F1',
  priority_accuracy: 'Priority accuracy',
  priority_macro_f1: 'Priority macro F1',
  roc_auc: 'ROC AUC',
  pr_auc: 'PR AUC',
  brier: 'Brier score',
  precision_at_threshold: 'Precision at threshold',
  recall_at_threshold: 'Recall at threshold',
  threshold: 'Alert threshold',
  test_breach_rate: 'Breach rate (test set)',
  test_tickets: 'Test tickets',
  train_snapshots: 'Training snapshots',
  test_snapshots: 'Test snapshots',
}

/** True / false when the model beats / trails the baseline on this metric; null when no baseline. */
export function beatsBaseline(metric: string, value: unknown, baseline: unknown): boolean | null {
  if (typeof value !== 'number' || typeof baseline !== 'number') return null
  return LOWER_IS_BETTER.has(metric) ? value < baseline : value > baseline
}

export function formatMetric(value: unknown): string {
  if (typeof value !== 'number') return String(value ?? '')
  return Number.isInteger(value) ? value.toLocaleString() : value.toFixed(3)
}
