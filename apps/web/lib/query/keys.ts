import type { Person } from '@components/Contexts/LHSessionContext'

export const queryKeys = {
  org: {
    detail: (slug: string) => ['org', slug] as const,
    users: (orgId: number) => ['org', orgId, 'users'] as const,
    usage: (orgId: number) => ['org', orgId, 'usage'] as const,
    admins: (orgId: number) => ['org', orgId, 'admins'] as const,
    inviteCodes: (orgId: number) => ['org', orgId, 'inviteCodes'] as const,
    roles: (orgId: number) => ['org', orgId, 'roles'] as const,
    auditLogs: (orgId: number) => ['org', orgId, 'auditLogs'] as const,
    automations: (orgId: number) => ['org', orgId, 'automations'] as const,
    apiTokens: (orgId: number) => ['org', orgId, 'apiTokens'] as const,
  },
  courses: {
    // What a person may see differs, so every reader ends its key with the person (`usePerson`):
    // `listFor` and `metaFor`, or the person last behind own additions. `list` and `meta` alone
    // are the prefixes that refresh the entries of everybody.
    list: (orgSlug: string) => ['courses', orgSlug] as const,
    listFor: (orgSlug: string, person: Person | undefined) => ['courses', orgSlug, person] as const,
    // Lists with drafts, for managing. An entry of its own per scope, or the course page's list would answer for it.
    mitEntwuerfen: (orgSlug: string, limit: number, person: Person | undefined) =>
      ['courses', orgSlug, 'mitEntwuerfen', limit, person] as const,
    detail: (uuid: string) => ['course', uuid] as const,
    meta: (uuid: string) => ['course', uuid, 'meta'] as const,
    metaFor: (uuid: string, person: Person | undefined) => ['course', uuid, 'meta', person] as const,
    contributors: (uuid: string) => ['course', uuid, 'contributors'] as const,
    updates: (uuid: string) => ['course', uuid, 'updates'] as const,
    rights: (uuid: string, person?: Person) => ['course', uuid, 'rights', ...(person === undefined ? [] : [person])] as const,
  },
  activity: {
    // Read by whoever opens the lesson; without the person the prefix for refreshing, like `meta` above.
    detail: (uuid: string, person?: Person) => ['activity', uuid, ...(person === undefined ? [] : [person])] as const,
    editorBootstrap: (uuid: string) => ['activity', uuid, 'editor-bootstrap'] as const,
    versions: (uuid: string) => ['activity', uuid, 'versions'] as const,
    state: (uuid: string) => ['activity', uuid, 'state'] as const,
  },
  trail: {
    org: (orgId: number) => ['trail', 'org', orgId] as const,
  },
  learning: {
    // Below 'courses', so whatever refreshes all course lists refreshes this one too; no provider has an empty slug.
    kursuebersicht: (userId: number | undefined) => ['courses', '', 'kursuebersicht', userId] as const,
    // One list of a provider's administration; like the courses above, reading takes the person too.
    verwaltung: (orgId: number, teil: 'personen' | 'kurse' | 'links') => ['verwaltung', orgId, teil] as const,
    verwaltungFor: (orgId: number, teil: 'personen' | 'kurse' | 'links', person: Person | undefined) =>
      ['verwaltung', orgId, teil, person] as const,
    // One course page: the course with its outline, and each version of a task that was opened. `kursseite` refreshes all of it.
    kursseite: (courseUuid: string) => ['kursseite', courseUuid] as const,
    kursseiteFor: (courseUuid: string, person: Person | undefined) => ['kursseite', courseUuid, 'stand', person] as const,
    // All versions of one task, for whoever has opened them.
    werkstattAufgabe: (courseUuid: string, taskId: string) => ['kursseite', courseUuid, 'aufgabe', taskId] as const,
    werkstattAufgabeFor: (courseUuid: string, taskId: string | null, fassung: number | null, person: Person | undefined) =>
      ['kursseite', courseUuid, 'aufgabe', taskId, fassung, person] as const,
    // Every task that was opened, for whoever has opened it.
    werkstattAufgaben: (courseUuid: string) => ['kursseite', courseUuid, 'aufgabe'] as const,
    // Asked again by itself every few seconds; what it finds refreshes the entries above, never this one.
    gespraechFor: (courseUuid: string, person: Person | undefined) => ['kursseite', courseUuid, 'gespraech', person] as const,
    uebernahmeFor: (courseUuid: string, person: Person | undefined) => ['kursseite', courseUuid, 'uebernahme', person] as const,
  },
  folders: {
    list: (orgId: number) => ['folders', orgId] as const,
    detail: (uuid: string) => ['folder', uuid] as const,
  },
  media: {
    list: (orgId: number) => ['media', orgId] as const,
    detail: (uuid: string) => ['media', uuid] as const,
  },
  community: {
    list: (orgId: number, page?: number) => ['communities', orgId, page] as const,
    detail: (uuid: string) => ['community', uuid] as const,
    rights: (uuid: string) => ['community', uuid, 'rights'] as const,
    discussions: (uuid: string, sort: string, page: number) => ['community', uuid, 'discussions', sort, page] as const,
    byCourse: (courseUuid: string) => ['community', 'byCourse', courseUuid] as const,
  },
  discussion: {
    detail: (uuid: string) => ['discussion', uuid] as const,
    comments: (uuid: string, page: number) => ['discussion', uuid, 'comments', page] as const,
    reactions: (uuid: string) => ['discussion', uuid, 'reactions'] as const,
  },
  assignments: {
    list: (orgSlug: string) => ['assignments', orgSlug] as const,
    // What it holds differs by person, the solutions of the tasks above all; "me" is whoever is signed in.
    // Without the person each of these is the prefix for refreshing and patching.
    detail: (uuid: string, person?: Person) => ['assignment', uuid, ...(person === undefined ? [] : [person])] as const,
    tasks: (uuid: string, person?: Person) => ['assignment', uuid, 'tasks', ...(person === undefined ? [] : [person])] as const,
    submission: (uuid: string, person?: Person) => ['assignment', uuid, 'submission', 'me', ...(person === undefined ? [] : [person])] as const,
    taskSubmission: (uuid: string, person?: Person) => ['assignment', uuid, 'task-submission', 'me', ...(person === undefined ? [] : [person])] as const,
    analytics: (uuid: string) => ['assignment', uuid, 'analytics'] as const,
    allSubmissions: (uuid: string) => ['assignment', uuid, 'submissions'] as const,
  },
  usergroups: {
    list: (orgId: number) => ['usergroups', orgId] as const,
    resources: (ugId: string, orgId: number) => ['usergroup', ugId, 'resources', orgId] as const,
    members: (ugId: string) => ['usergroup', ugId, 'members'] as const,
  },
  playgrounds: {
    list: (orgSlug: string | number) => ['playgrounds', orgSlug] as const,
    detail: (uuid: string) => ['playground', uuid] as const,
  },
  boards: {
    list: (orgSlug: string | number) => ['boards', orgSlug] as const,
    detail: (uuid: string) => ['board', uuid] as const,
    members: (uuid: string) => ['board', uuid, 'members'] as const,
  },
  podcasts: {
    list: (orgSlug: string) => ['podcasts', orgSlug] as const,
    detail: (uuid: string) => ['podcast', uuid] as const,
    meta: (uuid: string) => ['podcast', uuid, 'meta'] as const,
    episodes: (uuid: string) => ['podcast', uuid, 'episodes'] as const,
  },
  ai: {
    ragSessions: (orgSlug: string) => ['ai', 'rag', 'sessions', orgSlug] as const,
  },
  certifications: {
    detail: (uuid: string) => ['certification', uuid] as const,
    byCourse: (courseUuid: string) => ['certification', 'byCourse', courseUuid] as const,
  },
  analytics: {
    pipe: (orgId: number, pipeName: string, params: string) => ['analytics', orgId, 'pipe', pipeName, params] as const,
    detail: (orgId: number, queryName: string, params: string) => ['analytics', orgId, 'detail', queryName, params] as const,
    db: (orgId: number, queryName: string, params: string) => ['analytics', orgId, 'db', queryName, params] as const,
    planInfo: (orgId: number) => ['analytics', orgId, 'planInfo'] as const,
    status: () => ['analytics', 'status'] as const,
    coursePipe: (orgId: number, courseUuid: string, pipeName: string, params: string) => ['analytics', orgId, 'course', courseUuid, 'pipe', pipeName, params] as const,
    courseDetail: (orgId: number, courseUuid: string, queryName: string, params: string) => ['analytics', orgId, 'course', courseUuid, 'detail', queryName, params] as const,
  },
  audit: {
    user: (orgId: number, userId: number, days: number) => ['audit', orgId, 'user', userId, days] as const,
    summary: (orgId: number, userIds: string, days: number) => ['audit', orgId, 'summary', userIds, days] as const,
  },
  courseUsergroups: {
    resources: (courseUuid: string, orgId: number) => ['courseUsergroups', courseUuid, orgId] as const,
  },
  superadmin: {
    status: () => ['superadmin', 'status'] as const,
    orgs: () => ['superadmin', 'orgs'] as const,
    users: () => ['superadmin', 'users'] as const,
    analytics: () => ['superadmin', 'analytics'] as const,
    apiTokens: () => ['superadmin', 'apiTokens'] as const,
  },
  payments: {
    configs: (orgId: number) => ['payments', orgId, 'configs'] as const,
    offers: (orgId: number) => ['payments', orgId, 'offers'] as const,
    customers: (orgId: number) => ['payments', orgId, 'customers'] as const,
    groups: (orgId: number) => ['payments', orgId, 'groups'] as const,
  },
}
