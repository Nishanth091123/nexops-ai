import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { api } from '../../lib/api'
import { errorMessage, useToast } from '../../lib/toast'
import type { Department } from '../../lib/types'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Field, Input } from '../../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'
import { FormError } from '../AuthLayout'

export function DepartmentsPage() {
  const toast = useToast()
  const queryClient = useQueryClient()
  const departments = useQuery({ queryKey: ['departments'], queryFn: () => api.get<Department[]>('/departments') })
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [error, setError] = useState<string | null>(null)
  const create = useMutation({
    mutationFn: () => api.post<Department>('/departments', { name: name.trim(), description: description.trim() || null }),
    onSuccess: (d) => {
      toast.success(`Department ${d.name} created.`)
      setName('')
      setDescription('')
      setError(null)
      void queryClient.invalidateQueries({ queryKey: ['departments'] })
    },
    onError: (err) => setError(errorMessage(err)),
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (name.trim()) create.mutate()
  }

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card className="rounded-panel lg:col-span-2">
        <h2 className="mb-3 font-semibold">Departments</h2>
        {departments.isPending ? (
          <LoadingBlock rows={4} />
        ) : departments.isError ? (
          <ErrorState error={departments.error} onRetry={() => void departments.refetch()} />
        ) : departments.data.length === 0 ? (
          <EmptyState title="No departments yet" />
        ) : (
          <ul className="divide-y divide-border">
            {departments.data.map((d) => (
              <li key={d.id} className="py-3">
                <p className="font-medium">{d.name}</p>
                {d.description && <p className="text-sm text-text-muted">{d.description}</p>}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card className="self-start rounded-panel">
        <h2 className="mb-3 font-semibold">Add a department</h2>
        <form onSubmit={submit} className="space-y-3">
          <FormError message={error} />
          <Field label="Name">{(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />}</Field>
          <Field label="Description (optional)">{(p) => <Input {...p} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} />}</Field>
          <Button type="submit" disabled={!name.trim() || create.isPending}>
            <Plus className="size-4" /> {create.isPending ? 'Adding…' : 'Add department'}
          </Button>
        </form>
      </Card>
    </div>
  )
}
