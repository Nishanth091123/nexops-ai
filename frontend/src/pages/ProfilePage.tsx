import { useEffect } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Monitor, ShieldCheck } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { dateTime, relativeTime } from '../lib/format'
import { errorMessage, useToast } from '../lib/toast'
import type { CurrentUser, SessionInfo } from '../lib/types'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { Field, Input } from '../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../components/ui/States'
import { FormError } from './AuthLayout'
import { newPassword } from '../lib/validation'

const profileSchema = z.object({
  full_name: z.string().trim().min(1, 'Enter your name.').max(200),
  job_title: z.string().trim().max(120),
  phone: z.string().trim().max(40),
})
type ProfileValues = z.infer<typeof profileSchema>

const passwordSchema = z
  .object({ current_password: z.string().min(1, 'Enter your current password.'), new_password: newPassword, confirm: z.string() })
  .refine((v) => v.new_password === v.confirm, { message: 'The passwords do not match.', path: ['confirm'] })
  .refine((v) => v.new_password !== v.current_password, { message: 'Choose a password you have not used here.', path: ['new_password'] })
type PasswordValues = z.infer<typeof passwordSchema>

export function ProfilePage() {
  const { user } = useAuth()
  if (!user) return null
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <header>
        <h1 className="text-2xl font-semibold">Profile &amp; security</h1>
        <p className="text-sm text-text-muted">Manage your details, password and signed-in devices.</p>
      </header>
      <ProfileForm user={user} />
      <PasswordForm />
      <SessionsCard />
    </div>
  )
}

function ProfileForm({ user }: { user: CurrentUser }) {
  const { setUser } = useAuth()
  const toast = useToast()
  const { register, handleSubmit, formState, reset } = useForm<ProfileValues>({
    resolver: zodResolver(profileSchema),
    defaultValues: { full_name: user.full_name, job_title: user.job_title ?? '', phone: user.phone ?? '' },
  })
  useEffect(() => reset({ full_name: user.full_name, job_title: user.job_title ?? '', phone: user.phone ?? '' }), [user, reset])

  const onSubmit = handleSubmit(async (values) => {
    try {
      const updated = await api.patch<CurrentUser>('/auth/me', {
        full_name: values.full_name,
        job_title: values.job_title || null,
        phone: values.phone || null,
      })
      setUser(updated)
      toast.success('Profile saved.')
    } catch (err) {
      toast.error(err)
    }
  })

  return (
    <Card>
      <h2 className="text-lg font-semibold">Your details</h2>
      <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-3">
        <div>
          <dt className="text-text-muted">Email</dt>
          <dd className="break-all">{user.email}</dd>
        </div>
        <div>
          <dt className="text-text-muted">Department</dt>
          <dd>{user.department?.name ?? 'Not set'}</dd>
        </div>
        <div>
          <dt className="text-text-muted">Roles</dt>
          <dd className="flex flex-wrap gap-1">
            {user.roles.map((r) => (
              <Badge key={r} tone="primary">
                {r.replace('_', ' ')}
              </Badge>
            ))}
          </dd>
        </div>
      </dl>
      <form onSubmit={onSubmit} className="mt-5 grid gap-4 sm:grid-cols-3" noValidate>
        <Field label="Full name" error={formState.errors.full_name?.message}>
          {(p) => <Input {...p} autoComplete="name" {...register('full_name')} />}
        </Field>
        <Field label="Job title" error={formState.errors.job_title?.message}>
          {(p) => <Input {...p} autoComplete="organization-title" {...register('job_title')} />}
        </Field>
        <Field label="Phone" error={formState.errors.phone?.message}>
          {(p) => <Input {...p} type="tel" autoComplete="tel" {...register('phone')} />}
        </Field>
        <div className="sm:col-span-3">
          <Button type="submit" disabled={formState.isSubmitting || !formState.isDirty}>
            {formState.isSubmitting ? 'Saving…' : 'Save changes'}
          </Button>
        </div>
      </form>
    </Card>
  )
}

function PasswordForm() {
  const toast = useToast()
  const queryClient = useQueryClient()
  const { register, handleSubmit, formState, reset, setError } = useForm<PasswordValues>({ resolver: zodResolver(passwordSchema) })

  const onSubmit = handleSubmit(async (values) => {
    try {
      await api.post('/auth/password/change', { current_password: values.current_password, new_password: values.new_password })
      reset({ current_password: '', new_password: '', confirm: '' })
      toast.success('Password changed. Your other devices were signed out.')
      void queryClient.invalidateQueries({ queryKey: ['sessions'] })
    } catch (err) {
      setError('root', { message: errorMessage(err) })
    }
  })

  return (
    <Card>
      <h2 className="flex items-center gap-2 text-lg font-semibold">
        <ShieldCheck className="size-5 text-primary-soft" /> Change password
      </h2>
      <p className="text-sm text-text-muted">At least 12 characters. Common passwords and passwords containing your name or email are rejected.</p>
      <form onSubmit={onSubmit} className="mt-4 grid gap-4 sm:grid-cols-3" noValidate>
        <div className="sm:col-span-3">
          <FormError message={formState.errors.root?.message ?? null} />
        </div>
        <Field label="Current password" error={formState.errors.current_password?.message}>
          {(p) => <Input {...p} type="password" autoComplete="current-password" {...register('current_password')} />}
        </Field>
        <Field label="New password" error={formState.errors.new_password?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register('new_password')} />}
        </Field>
        <Field label="Confirm new password" error={formState.errors.confirm?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register('confirm')} />}
        </Field>
        <div className="sm:col-span-3">
          <Button type="submit" disabled={formState.isSubmitting}>
            {formState.isSubmitting ? 'Changing…' : 'Change password'}
          </Button>
        </div>
      </form>
    </Card>
  )
}

function SessionsCard() {
  const toast = useToast()
  const queryClient = useQueryClient()
  const sessions = useQuery({ queryKey: ['sessions'], queryFn: () => api.get<SessionInfo[]>('/auth/sessions') })
  const revoke = useMutation({
    mutationFn: (id: string) => api.delete<void>(`/auth/sessions/${id}`),
    onSuccess: () => {
      toast.success('Device signed out.')
      void queryClient.invalidateQueries({ queryKey: ['sessions'] })
    },
    onError: (err) => toast.error(err),
  })

  return (
    <Card>
      <h2 className="text-lg font-semibold">Signed-in devices</h2>
      <p className="text-sm text-text-muted">Sign out any device you do not recognise.</p>
      <div className="mt-4">
        {sessions.isPending ? (
          <LoadingBlock rows={2} />
        ) : sessions.isError ? (
          <ErrorState error={sessions.error} onRetry={() => void sessions.refetch()} />
        ) : sessions.data.length === 0 ? (
          <EmptyState title="No active sessions" />
        ) : (
          <ul className="divide-y divide-border">
            {sessions.data.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-3 py-3">
                <Monitor aria-hidden className="size-5 text-text-muted" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm">{s.user_agent ?? 'Unknown device'}</p>
                  <p className="text-xs text-text-muted">
                    {s.ip_address ?? 'Unknown IP'} · signed in {dateTime(s.created_at)} · last active {relativeTime(s.last_used_at ?? s.created_at)}
                  </p>
                </div>
                {s.current ? (
                  <Badge tone="success">This device</Badge>
                ) : (
                  <Button variant="secondary" size="sm" disabled={revoke.isPending} onClick={() => revoke.mutate(s.id)}>
                    Sign out
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  )
}
