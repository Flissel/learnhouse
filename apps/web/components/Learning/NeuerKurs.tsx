'use client'

import { useTranslation } from 'react-i18next'
import { useOrg } from '@components/Contexts/OrgContext'
import CreateCourseModal from '@components/Objects/Modals/Course/Create/CreateCourse'
import NewCourseButton from '@components/Objects/StyledElements/Buttons/NewCourseButton'
import Modal from '@components/Objects/StyledElements/Modal/Modal'
import AuthenticatedClientElement from '@components/Security/AuthenticatedClientElement'

/** "Neuer Kurs" with its dialog, for whoever may create courses at the opened provider. */
export default function NeuerKurs({ orgslug, offen, onOffen }: {
  orgslug: string
  offen: boolean
  onOffen: (offen: boolean) => void
}) {
  const { t } = useTranslation()
  const org = useOrg() as { id?: number } | null

  return (
    <AuthenticatedClientElement checkMethod="roles" action="create" ressourceType="courses" orgId={org?.id}>
      <Modal
        isDialogOpen={offen}
        onOpenChange={onOffen}
        minHeight="md"
        minWidth="lg"
        dialogContent={<CreateCourseModal closeModal={() => onOffen(false)} orgslug={orgslug} />}
        dialogTitle={t('courses.create_course')}
        dialogDescription={t('courses.create_new_course')}
        dialogTrigger={
          <button className="rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-black focus-visible:ring-offset-2">
            <NewCourseButton />
          </button>
        }
      />
    </AuthenticatedClientElement>
  )
}
