import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { errorMessage, useToast } from '../../lib/toast'
import type { AssignmentGroup, Page, Role, User } from '../../lib/types'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input } from '../../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'
import { FormError } from '../AuthLayout'

const STAFF_ROLES_FALLBACK = ['it_engineer', 'it_admin']

/** Active users whose roles let them work on tickets: the only people a group may contain. */
function useStaff() {
  const { can } = useAuth()
  const roles = useQuery({ queryKey: ['admin', 'roles'], queryFn: () => api.get<Role[]>('/roles'), enabled: can('role.manage') })
  const users = useQuery({
    queryKey: ['admin', 'users', { status: 'active', limit: 100 }],
    queryFn: () => api.get<Page<User>>('/users', { status: 'active', limit: 100 }),
  })
  const staffRoles = new Set(roles.data ? roles.data.filter((r) => r.permissions.includes('ticket.update')).map((r) => r.key) : STAFF_ROLES_FALLBACK)
  return { ...users, staff: (users.data?.items ?? []).filter((u) => u.roles.some((r) => staffRoles.has(r))) }
}

function invalidateGroups(queryClient: ReturnType<typeof useQueryClient>) {
  for (const key of ['assignment-groups', 'groups']) void queryClient.invalidateQueries({ queryKey: [key] })
}

export function GroupsPage() {
  const groups = useQuery({ queryKey: ['assignment-groups'], queryFn: () => api.get<AssignmentGroup[]>('/assignment-groups') })
  const [editing, setEditing] = useState<AssignmentGroup | 'new' | null>(null)
  const [deleting, setDeleting] = useState<AssignmentGroup | null>(null)

  return (
    <Card className="rounded-panel">
      <div className="mb-3 flex items-center justify-between gap-3">
        <div>
          <h2 className="font-semibold">Assignment groups</h2>
          <p className="text-sm text-text-muted">Teams that tickets are routed to. Only members of a ticket&apos;s group can be its assignee.</p>
        </div>
        <Button onClick={() => setEditing('new')}>
          <Plus className="size-4" /> New group
        </Button>
      </div>
      {groups.isPending ? (
        <LoadingBlock rows={4} />
      ) : groups.isError ? (
        <ErrorState error={groups.error} onRetry={() => void groups.refetch()} />
      ) : groups.data.length === 0 ? (
        <EmptyState title="No assignment groups yet" />
      ) : (
        <ul className="divide-y divide-border">
          {groups.data.map((g) => (
            <li key={g.id} className="flex flex-wrap items-start gap-3 py-3">
              <div className="min-w-0 flex-1">
                <p className="font-medium">{g.name}</p>
                {g.description && <p className="text-sm text-text-muted">{g.description}</p>}
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {g.members.length === 0 ? (
                    <span className="text-xs text-text-subtle">No members</span>
                  ) : (
                    g.members.map((m) => (
                      <Badge key={m.id} tone="primary">
                        {m.full_name}
                      </Badge>
                    ))
                  )}
                </div>
              </div>
              <Button variant="ghost" size="sm" onClick={() => setEditing(g)} aria-label={`Edit ${g.name}`}>
                <Pencil className="size-4" /> Edit
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setDeleting(g)} aria-label={`Delete ${g.name}`}>
                <Trash2 className="size-4" /> Delete
              </Button>
            </li>
          ))}
        </ul>
      )}
      {editing && <GroupDialog group={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
      {deleting && <DeleteDialog group={deleting} onClose={() => setDeleting(null)} />}
    </Card>
  )
}

function GroupDialog({ group, onClose }: { group: AssignmentGroup | null; onClose: () => void }) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const staff = useStaff()
  const [name, setName] = useState(group?.name ?? '')
  const [description, setDescription] = useState(group?.description ?? '')
  const [members, setMembers] = useState<string[]>(group?.members.map((m) => m.id) ?? [])
  const [error, setError] = useState<string | null>(null)

  const save = useMutation({
    mutationFn: () => {
      const body = { name: name.trim(), description: description.trim() || null, member_ids: members }
      return group ? api.patch<AssignmentGroup>(`/admin/assignment-groups/${group.id}`, body) : api.post<AssignmentGroup>('/admin/assignment-groups', body)
    },
    onSuccess: (g) => {
      toast.success(group ? `Group ${g.name} updated.` : `Group ${g.name} created.`)
      invalidateGroups(queryClient)
      onClose()
    },
    onError: (err) => setError(errorMessage(err)),
  })
  const toggle = (id: string) => setMembers((m) => (m.includes(id) ? m.filter((x) => x !== id) : [...m, id]))
  // Members already in the group stay listed even if they are not in the first page of users.
  const people = [...staff.staff.map((u) => ({ id: u.id, full_name: u.full_name })), ...(group?.members ?? []).filter((m) => !staff.staff.some((u) => u.id === m.id))]

  return (
    <Dialog
      open
      onClose={onClose}
      title={group ? `Edit ${group.name}` : 'New assignment group'}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? 'Saving…' : 'Save'}
          </Button>
        </>
      }
    >
      <FormError message={error} />
      <Field label="Name">{(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />}</Field>
      <Field label="Description (optional)">{(p) => <Input {...p} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} />}</Field>
      <fieldset className="space-y-1.5">
        <legend className="text-sm font-medium">Members (IT staff)</legend>
        {staff.isPending ? (
          <LoadingBlock rows={2} />
        ) : staff.isError ? (
          <ErrorState error={staff.error} onRetry={() => void staff.refetch()} />
        ) : people.length === 0 ? (
          <p className="text-sm text-text-muted">No active IT staff yet. Invite an IT Engineer first.</p>
        ) : (
          <div className="grid max-h-56 gap-1.5 overflow-y-auto sm:grid-cols-2">
            {people.map((u) => (
              <label key={u.id} className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="size-4 accent-primary" checked={members.includes(u.id)} onChange={() => toggle(u.id)} />
                {u.full_name}
              </label>
            ))}
          </div>
        )}
      </fieldset>
    </Dialog>
  )
}

function DeleteDialog({ group, onClose }: { group: AssignmentGroup; onClose: () => void }) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const remove = useMutation({
    mutationFn: () => api.delete<void>(`/admin/assignment-groups/${group.id}`),
    onSuccess: () => {
      toast.success(`Group ${group.name} deleted.`)
      invalidateGroups(queryClient)
      void queryClient.invalidateQueries({ queryKey: ['categories'] })
      onClose()
    },
    onError: (err) => setError(errorMessage(err)),
  })
  return (
    <Dialog
      open
      onClose={onClose}
      title={`Delete ${group.name}?`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {remove.isPending ? 'Deleting…' : 'Delete group'}
          </Button>
        </>
      }
    >
      <FormError message={error} />
      <p className="text-sm text-text-muted">
        Groups with open tickets cannot be deleted. Closed tickets and categories that used this group as their default keep working without a group.
      </p>
    </Dialog>
  )
}
