import { useState, type FormEvent } from 'react'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MailPlus, Pencil, Search } from 'lucide-react'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { ROLE_LABEL } from '../../lib/admin'
import { relativeTime } from '../../lib/format'
import { errorMessage, useToast } from '../../lib/toast'
import type { Department, Page, Role, User, UserStatus } from '../../lib/types'
import { Badge, type BadgeTone } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Input, Select } from '../../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'
import { FormError } from '../AuthLayout'

const STATUS_TONE: Record<UserStatus, BadgeTone> = { active: 'success', invited: 'primary', disabled: 'neutral' }
const BUILT_IN_ROLES = ['employee', 'it_engineer', 'it_admin']

function useRoleOptions(): { key: string; name: string }[] {
  const { can } = useAuth()
  const roles = useQuery({ queryKey: ['admin', 'roles'], queryFn: () => api.get<Role[]>('/roles'), enabled: can('role.manage') })
  return roles.data?.map((r) => ({ key: r.key, name: r.name })) ?? BUILT_IN_ROLES.map((key) => ({ key, name: ROLE_LABEL[key] ?? key }))
}

export function UsersPage() {
  const [q, setQ] = useState('')
  const [filters, setFilters] = useState<{ q: string; role: string; status: string }>({ q: '', role: '', status: '' })
  const [inviting, setInviting] = useState(false)
  const [editing, setEditing] = useState<User | null>(null)
  const roleOptions = useRoleOptions()
  const users = useInfiniteQuery({
    queryKey: ['admin', 'users', filters],
    queryFn: ({ pageParam }) => api.get<Page<User>>('/users', { ...filters, limit: 25, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
  const rows = users.data?.pages.flatMap((p) => p.items) ?? []
  const roleName = (key: string) => roleOptions.find((r) => r.key === key)?.name ?? ROLE_LABEL[key] ?? key

  const search = (e: FormEvent) => {
    e.preventDefault()
    setFilters((f) => ({ ...f, q: q.trim() }))
  }

  return (
    <Card className="rounded-panel">
      <div className="flex flex-wrap items-center gap-3">
        <form role="search" onSubmit={search} className="relative min-w-64 flex-1">
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-text-subtle" />
          <Input aria-label="Search users" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or email" className="pl-9" />
        </form>
        <Select aria-label="Role" value={filters.role} onChange={(e) => setFilters((f) => ({ ...f, role: e.target.value }))} className="w-44">
          <option value="">Any role</option>
          {roleOptions.map((r) => (
            <option key={r.key} value={r.key}>
              {r.name}
            </option>
          ))}
        </Select>
        <Select aria-label="Status" value={filters.status} onChange={(e) => setFilters((f) => ({ ...f, status: e.target.value }))} className="w-36">
          <option value="">Any status</option>
          <option value="active">Active</option>
          <option value="invited">Invited</option>
          <option value="disabled">Disabled</option>
        </Select>
        <Button onClick={() => setInviting(true)}>
          <MailPlus className="size-4" /> Invite user
        </Button>
      </div>

      <div className="mt-4">
        {users.isPending ? (
          <LoadingBlock rows={6} />
        ) : users.isError ? (
          <ErrorState error={users.error} onRetry={() => void users.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState title="No users match these filters" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="text-xs text-text-muted">
                <tr className="border-b border-border">
                  <th scope="col" className="py-2 pr-3 font-medium">Name</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Department</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Roles</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Status</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Last sign-in</th>
                  <th scope="col" className="py-2 font-medium"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((u) => (
                  <tr key={u.id} className="border-b border-border/60 last:border-0">
                    <td className="py-2.5 pr-3">
                      <p className="font-medium">{u.full_name}</p>
                      <p className="text-xs text-text-muted">{u.email}</p>
                    </td>
                    <td className="py-2.5 pr-3 text-text-muted">{u.department?.name ?? '—'}</td>
                    <td className="py-2.5 pr-3">
                      <div className="flex flex-wrap gap-1">
                        {u.roles.map((r) => (
                          <Badge key={r} tone={r === 'it_admin' ? 'ai' : r === 'it_engineer' ? 'primary' : 'neutral'}>
                            {roleName(r)}
                          </Badge>
                        ))}
                      </div>
                    </td>
                    <td className="py-2.5 pr-3">
                      <Badge tone={STATUS_TONE[u.status]}>{u.status}</Badge>
                    </td>
                    <td className="py-2.5 pr-3 text-text-muted">{u.last_login_at ? relativeTime(u.last_login_at) : 'Never'}</td>
                    <td className="py-2.5 text-right">
                      <Button variant="ghost" size="sm" onClick={() => setEditing(u)} aria-label={`Edit ${u.full_name}`}>
                        <Pencil className="size-4" /> Edit
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {users.hasNextPage && (
              <div className="mt-4 text-center">
                <Button variant="secondary" disabled={users.isFetchingNextPage} onClick={() => void users.fetchNextPage()}>
                  {users.isFetchingNextPage ? 'Loading…' : 'Load more'}
                </Button>
              </div>
            )}
          </div>
        )}
      </div>
      {inviting && <InviteDialog roleOptions={roleOptions} onClose={() => setInviting(false)} />}
      {editing && <EditUserDialog user={editing} roleOptions={roleOptions} onClose={() => setEditing(null)} />}
    </Card>
  )
}

function useDepartments() {
  return useQuery({ queryKey: ['departments'], queryFn: () => api.get<Department[]>('/departments') })
}

function RolePicker({ options, value, onChange }: { options: { key: string; name: string }[]; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <fieldset className="space-y-1.5">
      <legend className="text-sm font-medium">Roles</legend>
      <div className="flex flex-wrap gap-3">
        {options.map((r) => (
          <label key={r.key} className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={value.includes(r.key)}
              onChange={(e) => onChange(e.target.checked ? [...value, r.key] : value.filter((k) => k !== r.key))}
              className="size-4 accent-primary"
            />
            {r.name}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

function InviteDialog({ roleOptions, onClose }: { roleOptions: { key: string; name: string }[]; onClose: () => void }) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const departments = useDepartments()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [dept, setDept] = useState('')
  const [roles, setRoles] = useState<string[]>(['employee'])
  const [error, setError] = useState<string | null>(null)
  // One key per dialog: a double click or retry cannot send two invitations.
  const [idempotencyKey] = useState(() => crypto.randomUUID())
  const invite = useMutation({
    mutationFn: () =>
      api.post<User>('/users/invitations', { email: email.trim(), full_name: name.trim(), department_id: dept || null, role_keys: roles }, { 'Idempotency-Key': idempotencyKey }),
    onSuccess: (u) => {
      toast.success(`Invitation sent to ${u.email}. The link is valid for 7 days.`)
      void queryClient.invalidateQueries({ queryKey: ['admin', 'users'] })
      onClose()
    },
    onError: (err) => setError(errorMessage(err)),
  })
  const valid = /.+@.+\..+/.test(email.trim()) && name.trim() && roles.length > 0

  return (
    <Dialog
      open
      onClose={onClose}
      title="Invite a user"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button disabled={!valid || invite.isPending} onClick={() => invite.mutate()}>
            {invite.isPending ? 'Sending…' : 'Send invitation'}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormError message={error} />
        <Field label="Work email">{(p) => <Input {...p} type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={254} />}</Field>
        <Field label="Full name">{(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />}</Field>
        <Field label="Department">
          {(p) => (
            <Select {...p} value={dept} onChange={(e) => setDept(e.target.value)}>
              <option value="">None</option>
              {departments.data?.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </Select>
          )}
        </Field>
        <RolePicker options={roleOptions} value={roles} onChange={setRoles} />
        <p className="text-xs text-text-muted">The person sets their own password from the emailed link. Without SMTP configured, the email is saved to the development mailbox instead of being sent.</p>
      </div>
    </Dialog>
  )
}

function EditUserDialog({ user, roleOptions, onClose }: { user: User; roleOptions: { key: string; name: string }[]; onClose: () => void }) {
  const toast = useToast()
  const { user: me } = useAuth()
  const queryClient = useQueryClient()
  const departments = useDepartments()
  const [name, setName] = useState(user.full_name)
  const [dept, setDept] = useState(user.department?.id ?? '')
  const [roles, setRoles] = useState<string[]>(user.roles)
  const [error, setError] = useState<string | null>(null)
  const isSelf = me?.id === user.id

  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.patch<User>(`/users/${user.id}`, body),
    onSuccess: (_u, body) => {
      toast.success('status' in body ? (body.status === 'disabled' ? 'User disabled and signed out everywhere.' : 'User enabled.') : 'User updated.')
      void queryClient.invalidateQueries({ queryKey: ['admin', 'users'] })
      onClose()
    },
    onError: (err) => setError(errorMessage(err)),
  })
  const resend = useMutation({
    mutationFn: () => api.post<User>(`/users/${user.id}/invitations`),
    onSuccess: () => {
      toast.success(`A new invitation was sent to ${user.email}. Earlier links no longer work.`)
      void queryClient.invalidateQueries({ queryKey: ['admin', 'users'] })
    },
    onError: (err) => setError(errorMessage(err)),
  })

  return (
    <Dialog
      open
      onClose={onClose}
      title={`Edit ${user.full_name}`}
      footer={
        <>
          {user.status === 'invited' && (
            <Button variant="secondary" className="mr-auto" disabled={resend.isPending} onClick={() => resend.mutate()}>
              <MailPlus className="size-4" /> {resend.isPending ? 'Sending…' : 'Resend invitation'}
            </Button>
          )}
          {user.status !== 'invited' && !isSelf && (
            <Button
              variant={user.status === 'disabled' ? 'secondary' : 'danger'}
              className="mr-auto"
              disabled={save.isPending}
              onClick={() => save.mutate({ status: user.status === 'disabled' ? 'active' : 'disabled' })}
            >
              {user.status === 'disabled' ? 'Enable user' : 'Disable user'}
            </Button>
          )}
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            disabled={!name.trim() || roles.length === 0 || save.isPending}
            onClick={() => save.mutate({ full_name: name.trim(), department_id: dept || null, role_keys: roles })}
          >
            Save
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormError message={error} />
        <p className="text-sm text-text-muted">{user.email}</p>
        <Field label="Full name">{(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />}</Field>
        <Field label="Department">
          {(p) => (
            <Select {...p} value={dept} onChange={(e) => setDept(e.target.value)}>
              <option value="">None</option>
              {departments.data?.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </Select>
          )}
        </Field>
        <RolePicker options={roleOptions} value={roles} onChange={setRoles} />
        {user.status === 'invited' && <p className="text-xs text-text-muted">This person has not accepted the invitation yet. Resending emails a new link and makes the old one stop working.</p>}
        {isSelf && <p className="text-xs text-text-muted">You cannot disable your own account or remove your own administrator role.</p>}
      </div>
    </Dialog>
  )
}
