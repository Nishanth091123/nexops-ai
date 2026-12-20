import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { CalendarClock } from 'lucide-react'
import { api } from '../../lib/api'
import { useToast } from '../../lib/toast'
import type { TicketDetail } from '../../lib/types'
import { Card } from '../ui/Card'
import { Button } from '../ui/Button'
import { Input } from '../ui/Field'

function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** The engineer sets the date the requester sees as "Expected fix by". The requester is notified. */
export function EtaCard({ ticket: t, onSaved }: { ticket: TicketDetail; onSaved: (t: TicketDetail) => void }) {
  const toast = useToast()
  const [value, setValue] = useState(toLocalInput(t.eta_at))
  const save = useMutation({
    mutationFn: (eta: string | null) => api.put<TicketDetail>(`/tickets/${t.id}/eta`, { eta_at: eta }),
    onSuccess: (data) => {
      onSaved(data)
      toast.success(data.eta_at ? 'Expected fix date shared with the requester.' : 'Expected fix date cleared.')
    },
    onError: toast.error,
  })
  return (
    <Card className="rounded-panel">
      <h2 className="mb-2 flex items-center gap-2 font-semibold">
        <CalendarClock className="size-5 text-primary-soft" /> Expected fix date
      </h2>
      <p className="mb-3 text-xs text-text-muted">Shown to the requester in their portal. They get a notification when you change it.</p>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (value) save.mutate(new Date(value).toISOString())
        }}
      >
        <Input aria-label="Expected fix date" type="datetime-local" value={value} onChange={(e) => setValue(e.target.value)} className="min-w-0 flex-1" />
        <Button type="submit" size="sm" className="h-10" disabled={!value || save.isPending}>
          Save
        </Button>
        {t.eta_at && (
          <Button variant="ghost" size="sm" className="h-10" disabled={save.isPending} onClick={() => { setValue(''); save.mutate(null) }}>
            Clear
          </Button>
        )}
      </form>
    </Card>
  )
}
