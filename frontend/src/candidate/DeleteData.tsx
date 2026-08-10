import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api/client'
import { ConfirmAction } from '../components/ConfirmAction'

export function DeleteData() {
  const queryClient = useQueryClient()
  const [deleted, setDeleted] = useState(false)

  const deleteAll = async () => {
    await api('delete', '/api/v1/me/data')
    await Promise.all(
      ['resumes', 'projects', 'interviews'].map((key) =>
        queryClient.invalidateQueries({ queryKey: [key] }),
      ),
    )
    setDeleted(true)
  }

  return (
    <div>
      <p className="mb-4 max-w-prose">
        You can delete your resumes, projects, code analyses, interviews and reports at any time.
      </p>
      <ConfirmAction
        trigger="Delete my data"
        question="Delete everything you have added here?"
        detail="Resumes, projects, code analyses, interviews and reports are removed for good. Reviewers lose them too. Your account stays."
        confirm="Delete everything"
        cancel="Keep my data"
        danger
        onConfirm={deleteAll}
      />
      <p role="status" className="mt-3">
        {deleted && 'Your data has been deleted.'}
      </p>
    </div>
  )
}
