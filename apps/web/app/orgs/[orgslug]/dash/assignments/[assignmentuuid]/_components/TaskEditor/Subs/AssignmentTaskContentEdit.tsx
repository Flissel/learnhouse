import { useAssignmentsTask, useAssignmentsTaskDispatch } from '@components/Contexts/Assignments/AssignmentsTaskContext';
import { useLHSession } from '@components/Contexts/LHSessionContext';
import React, { useEffect } from 'react'
import TaskQuizObject from './TaskTypes/TaskQuizObject';
import TaskFileObject from './TaskTypes/TaskFileObject';
import TaskFormObject from './TaskTypes/TaskFormObject';
import TaskCodeObject from './TaskTypes/TaskCodeObject';
import TaskShortAnswerObject from './TaskTypes/TaskShortAnswerObject';
import TaskNumberAnswerObject from './TaskTypes/TaskNumberAnswerObject';

function AssignmentTaskContentEdit() {
    const session = useLHSession() as any;
    const access_token = session?.data?.tokens?.access_token;
    const assignmentTaskStateHook = useAssignmentsTaskDispatch() as any
    const assignment_task = useAssignmentsTask() as any

    useEffect(() => {
    }
        , [assignment_task, assignmentTaskStateHook])

    // The editor saves what it was given: without the solutions it would erase them and cost learners their points.
    if (assignment_task?.assignmentTask.answer_key_withheld) {
        return (
            <p className="text-sm font-medium text-gray-600" role="status">
                Diese Frage wurde ohne ihre Lösungen geladen. Damit sie nicht verloren gehen, lässt sich der Inhalt hier nicht bearbeiten.
            </p>
        )
    }

    return (
        <div>
            {assignment_task?.assignmentTask.assignment_type === 'QUIZ' && <TaskQuizObject view='teacher' />}
            {assignment_task?.assignmentTask.assignment_type === 'FILE_SUBMISSION' && <TaskFileObject view='teacher' />}
            {assignment_task?.assignmentTask.assignment_type === 'FORM' && <TaskFormObject view='teacher' assignmentTaskUUID={assignment_task?.assignmentTask.assignment_task_uuid} />}
            {assignment_task?.assignmentTask.assignment_type === 'CODE' && <TaskCodeObject view='teacher' />}
            {assignment_task?.assignmentTask.assignment_type === 'SHORT_ANSWER' && <TaskShortAnswerObject view='teacher' />}
            {assignment_task?.assignmentTask.assignment_type === 'NUMBER_ANSWER' && <TaskNumberAnswerObject view='teacher' />}
        </div>
    )
}

export default AssignmentTaskContentEdit