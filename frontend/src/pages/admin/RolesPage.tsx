import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Lock, Pencil, Plus } from 'lucide-react'
import { api } from '../../lib/api'
import { groupPermissions } from '../../lib/admin'
import { errorMessage, useToast } from '../../lib/toast'
import type { PermissionInfo, Role } from '../../lib/types'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input, Textarea } from '../../components/ui/Field'
import { ErrorState, LoadingBlock } from '../../components/ui/States'
import { FormError } from '../AuthLayout'

export function RolesPage() {
  const roles = useQuery({ queryKey: ['admin', 'roles'], queryFn: () => api.get<Role[]>('/roles') })
  const permissions = useQuery({ queryKey: ['admin', 'permissions'], queryFn: () => api.get<PermissionInfo[]>('/permissions') })
  const [editing, setEditing] = useState<Role | 'new' | null>(null)

  if (roles.isPending || permissions.isPending) return <LoadingBlock rows={6} />
  if (roles.isError) return <ErrorState error={roles.error} onRetry={() => void roles.refetch()} />
  if (permissions.isError) return <ErrorState error={permissions.error} onRetry={() => void permissions.refetch()} />

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-text-muted">Built-in roles can gain permissions but cannot be renamed or lose any. Custom roles are fully editable.</p>
        <Button onClick={() => setEditing('new')}>
          <Plus className="size-4" /> New role
        </Button>
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        {roles.data.map((r) => (
          <Card key={r.id} className="rounded-panel">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="flex items-center gap-2 font-semibold">
                  {r.name} {r.is_system && <Lock aria-label="Built-in role" className="size-3.5 text-text-subtle" />}
                </h2>
                <p className="font-mono text-xs text-text-muted">{r.key}</p>
              </div>
              <Button variant="ghost" size="sm" onClick={() => setEditing(r)} aria-label={`Edit ${r.name}`}>
                <Pencil className="size-4" /> Edit
              </Button>
            </div>
            {r.description && <p className="mt-2 text-sm text-text-muted">{r.description}</p>}
            <p className="mt-3 text-xs font-medium text-text-muted">{r.permissions.length} permissions</p>
            <div className="mt-2 flex flex-wrap gap-1">
              {r.permissions.map((p) => (
                <Badge key={p} className="font-mono">{p}</Badge>
              ))}
            </div>
          </Card>
        ))}
      </div>
      {editing && <RoleDialog role={editing === 'new' ? null : editing} permissions={permissions.data} onClose={() => setEditing(null)} />}
    </div>
  )
}

function RoleDialog({ role, permissions, onClose }: { role: Role | null; permissions: PermissionInfo[]; onClose: () => void }) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const [key, setKey] = useState(role?.key ?? '')
  const [name, setName] = useState(role?.name ?? '')
  const [description, setDescription] = useState(role?.description ?? '')
  const [selected, setSelected] = useState<string[]>(role?.permissions ?? [])
  const [error, setError] = useState<string | null>(null)
  const locked = new Set(role?.is_system ? role.permissions : [])
  const keyValid = /^[a-z][a-z0-9_]{2,63}$/.test(key)

  const save = useMutation({
    mutationFn: () => {
      const body = { key, name: name.trim(), description: description.trim() || null, permissions: selected }
      return role ? api.put<Role>(`/roles/${role.id}`, body) : api.post<Role>('/roles', body)
    },
    onSuccess: () => {
      toast.success(role ? 'Role updated.' : 'Role created.')
      void queryClient.invalidateQueries({ queryKey: ['admin', 'roles'] })
      onClose()
    },
    onError: (err) => setError(errorMessage(err)),
  })

  return (
    <Dialog
      open
      onClose={onClose}
      title={role ? `Edit role: ${role.name}` : 'New role'}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button disabled={!keyValid || !name.trim() || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? 'Saving…' : 'Save role'}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormError message={error} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Key" error={key && !keyValid ? 'Lowercase letters, digits and _ (3–64).' : undefined}>
            {(p) => <Input {...p} value={key} disabled={role?.is_system} onChange={(e) => setKey(e.target.value)} className="font-mono" />}
          </Field>
          <Field label="Name">{(p) => <Input {...p} value={name} disabled={role?.is_system} onChange={(e) => setName(e.target.value)} maxLength={120} />}</Field>
        </div>
        <Field label="Description">{(p) => <Textarea {...p} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} />}</Field>
        <div className="max-h-72 space-y-3 overflow-y-auto rounded-control border border-border p-3">
          {groupPermissions(permissions).map(([group, perms]) => (
            <fieldset key={group}>
              <legend className="mb-1 text-xs font-semibold tracking-wide text-text-muted uppercase">{group}</legend>
              {perms.map((p) => (
                <label key={p.code} className="flex items-start gap-2 py-1 text-sm">
                  <input
                    type="checkbox"
                    className="mt-0.5 size-4 accent-primary"
                    checked={selected.includes(p.code)}
                    disabled={locked.has(p.code)}
                    onChange={(e) => setSelected((s) => (e.target.checked ? [...s, p.code] : s.filter((c) => c !== p.code)))}
                  />
                  <span>
                    <span className="font-mono text-xs">{p.code}</span>
                    <span className="block text-xs text-text-muted">{p.description}</span>
                  </span>
                </label>
              ))}
            </fieldset>
          ))}
        </div>
      </div>
    </Dialog>
  )
}
