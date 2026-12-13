import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CornerDownRight, Pencil, Plus } from 'lucide-react'
import { api } from '../../lib/api'
import { errorMessage, useToast } from '../../lib/toast'
import type { AssignmentGroup, Category } from '../../lib/types'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input, Select, Textarea } from '../../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'
import { FormError } from '../AuthLayout'

interface Editable {
  id: string | null
  parentId: string | null
  name: string
  description: string | null
  default_group_id: string | null
  is_active: boolean
}

export function CategoriesPage() {
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => api.get<Category[]>('/ticket-categories') })
  const groups = useQuery({ queryKey: ['assignment-groups'], queryFn: () => api.get<AssignmentGroup[]>('/assignment-groups') })
  const [editing, setEditing] = useState<Editable | null>(null)
  const groupName = (id: string | null) => (id ? (groups.data?.find((g) => g.id === id)?.name ?? '—') : '—')

  if (categories.isPending) return <LoadingBlock rows={6} />
  if (categories.isError) return <ErrorState error={categories.error} onRetry={() => void categories.refetch()} />

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-sm text-text-muted">
          Categories route new tickets to their default assignment group. Deactivated categories stay on existing tickets but cannot be picked for new ones.
        </p>
        <Button onClick={() => setEditing({ id: null, parentId: null, name: '', description: null, default_group_id: null, is_active: true })}>
          <Plus className="size-4" /> New category
        </Button>
      </div>
      {categories.data.length === 0 ? (
        <Card>
          <EmptyState title="No categories yet" />
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {categories.data.map((c) => (
            <Card key={c.id} className="rounded-panel">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h2 className="flex items-center gap-2 font-semibold">
                    {c.name} {!c.is_active && <Badge>Inactive</Badge>}
                  </h2>
                  <p className="text-xs text-text-muted">Default group: {groupName(c.default_group_id)}</p>
                  {c.description && <p className="mt-1 text-sm text-text-muted">{c.description}</p>}
                </div>
                <div className="flex shrink-0 gap-1">
                  <Button variant="ghost" size="sm" aria-label={`Add subcategory to ${c.name}`} onClick={() => setEditing({ id: null, parentId: c.id, name: '', description: null, default_group_id: null, is_active: true })}>
                    <Plus className="size-4" /> Sub
                  </Button>
                  <Button variant="ghost" size="sm" aria-label={`Edit ${c.name}`} onClick={() => setEditing({ id: c.id, parentId: null, name: c.name, description: c.description, default_group_id: c.default_group_id, is_active: c.is_active })}>
                    <Pencil className="size-4" />
                  </Button>
                </div>
              </div>
              <ul className="mt-3 space-y-1">
                {c.subcategories.map((s) => (
                  <li key={s.id} className="flex items-center justify-between gap-2 rounded-control px-2 py-1 hover:bg-surface-2">
                    <span className="flex items-center gap-2 text-sm">
                      <CornerDownRight aria-hidden className="size-3.5 text-text-subtle" /> {s.name}
                      {!s.is_active && <Badge>Inactive</Badge>}
                      {s.default_group_id && <span className="text-xs text-text-muted">→ {groupName(s.default_group_id)}</span>}
                    </span>
                    <Button variant="ghost" size="sm" aria-label={`Edit ${s.name}`} onClick={() => setEditing({ id: s.id, parentId: c.id, name: s.name, description: null, default_group_id: s.default_group_id, is_active: s.is_active })}>
                      <Pencil className="size-3.5" />
                    </Button>
                  </li>
                ))}
                {c.subcategories.length === 0 && <li className="px-2 text-xs text-text-subtle">No subcategories</li>}
              </ul>
            </Card>
          ))}
        </div>
      )}
      {editing && <CategoryDialog value={editing} groups={groups.data ?? []} parentName={categories.data.find((c) => c.id === editing.parentId)?.name} onClose={() => setEditing(null)} />}
    </div>
  )
}

function CategoryDialog({ value, groups, parentName, onClose }: { value: Editable; groups: AssignmentGroup[]; parentName?: string; onClose: () => void }) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const [name, setName] = useState(value.name)
  const [description, setDescription] = useState(value.description ?? '')
  const [group, setGroup] = useState(value.default_group_id ?? '')
  const [active, setActive] = useState(value.is_active)
  const [error, setError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = { name: name.trim(), default_group_id: group || null, is_active: active }
      // Subcategory descriptions are not listed by the API, so only send one when it was edited here.
      if (!value.parentId || description.trim()) body.description = description.trim() || null
      if (value.id) return api.patch(`/admin/categories/${value.id}`, body)
      return api.post('/admin/categories', { ...body, parent_id: value.parentId })
    },
    onSuccess: () => {
      toast.success(value.id ? 'Category updated.' : 'Category created.')
      void queryClient.invalidateQueries({ queryKey: ['categories'] })
      onClose()
    },
    onError: (err) => setError(errorMessage(err)),
  })
  const title = value.id ? `Edit ${value.name}` : value.parentId ? `New subcategory of ${parentName ?? 'category'}` : 'New category'

  return (
    <Dialog
      open
      onClose={onClose}
      title={title}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? 'Saving…' : 'Save'}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormError message={error} />
        <Field label="Name">{(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />}</Field>
        <Field label="Description (optional)">{(p) => <Textarea {...p} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} />}</Field>
        <Field label="Default assignment group" hint="New tickets in this category are routed here.">
          {(p) => (
            <Select {...p} value={group} onChange={(e) => setGroup(e.target.value)}>
              <option value="">None</option>
              {groups.map((g) => (
                <option key={g.id} value={g.id}>{g.name}</option>
              ))}
            </Select>
          )}
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4 accent-primary" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active (can be chosen for new tickets)
        </label>
      </div>
    </Dialog>
  )
}
