'use client';
import React, { useEffect, useState, useCallback, useMemo } from 'react';
import { useLHSession, usePerson, usePersonDerAnsicht } from '@components/Contexts/LHSessionContext';
import useAdminStatus from '@components/Hooks/useAdminStatus';
import { useCourseRights } from '@components/Hooks/useCourseRights';
import { usePathname, useRouter } from 'next/navigation';
import PageLoading from '@components/Objects/Loaders/PageLoading';
import { getUriWithOrg } from '@services/config/config';
import { useOrg } from '@components/Contexts/OrgContext';
import { useQuery } from '@tanstack/react-query';
import { queryKeys } from '@/lib/query/keys';
import { getAPIUrl } from '@services/config/config';
import { apiFetch } from '@services/utils/ts/requests';
import ErrorUI from '@components/Objects/StyledElements/Error/Error';

type AuthorizationProps = {
  children: React.ReactNode;
  authorizationMode: 'component' | 'page';
};

// This component wraps the whole dashboard layout, so gate all of it: the old
// allow-list named 3 sections and left /dash plus 10 others open to any member.
const ADMIN_PATH_PREFIX = '/dash';

// The editor of one course is open to whoever may change that course: a course lead needs no role
// at the organization, so the right to the course decides there. The same goes for its assignments.
const COURSE_EDITOR_PATH = /^\/dash\/courses\/course\/([^/]+)/;
const ASSIGNMENT_PATH = /^\/dash\/assignments\/([^/]+)/;

const AdminAuthorization: React.FC<AuthorizationProps> = ({ children, authorizationMode }) => {
  const session = useLHSession() as any;
  const org = useOrg() as any;
  const pathname = usePathname();
  const router = useRouter();
  const { isAdmin, loading } = useAdminStatus() as any
  // `null` is "not decided yet", distinct from a decided `false`. The decision
  // is made in an effect, which runs after the commit — so a `false` initial
  // state paints the denial page for a frame on every load, including for the
  // admins about to be let in. Only `false` means denied.
  const [isAuthorized, setIsAuthorized] = useState<boolean | null>(null);

  const isUserAuthenticated = useMemo(() => session.status === 'authenticated', [session.status]);

  const isAdminPath = useMemo(() => {
    if (typeof pathname !== 'string') return false;
    // The trailing check keeps a hypothetical sibling like /dashboard out.
    return pathname === ADMIN_PATH_PREFIX || pathname.startsWith(`${ADMIN_PATH_PREFIX}/`);
  }, [pathname]);

  // Asked without a role only. Signed out nothing is asked, but the last answer is kept: whoever comes
  // back must not find the editor, and what they typed there, replaced by a loading screen.
  const withoutRole = authorizationMode === 'page' && !loading && !isAdmin;
  const editedCourse = withoutRole ? COURSE_EDITOR_PATH.exec(pathname ?? '')?.[1] : undefined;
  const editedAssignment = withoutRole ? ASSIGNMENT_PATH.exec(pathname ?? '')?.[1] : undefined;
  const accessToken: string | undefined = session.data?.tokens?.access_token;
  const signedIn = usePerson();
  const person = usePersonDerAnsicht();
  // The page itself reads the assignment under the same key.
  const assignmentUuid = editedAssignment ? `assignment_${editedAssignment}` : '';
  const { data: assignment, error: assignmentError } = useQuery<{ course_uuid?: string | null }>({
    queryKey: queryKeys.assignments.detail(assignmentUuid, person),
    queryFn: () => apiFetch(`${getAPIUrl()}assignments/${assignmentUuid}`, accessToken),
    enabled: assignmentUuid !== '' && !!accessToken && person !== undefined && person === signedIn,
    staleTime: 60_000,
  });
  const courseUuid = editedCourse ? `course_${editedCourse}` : (editedAssignment && assignment?.course_uuid) || '';
  const { rights: courseRights, error: rightsError } = useCourseRights(courseUuid);

  const asksCourse = isUserAuthenticated && (editedCourse ?? editedAssignment) !== undefined;
  const courseError = accessToken ? assignmentError ?? rightsError : { status: 401, message: 'not authenticated' };
  const mayEditCourse = asksCourse && courseRights?.permissions?.update === true;
  const stillAsking = courseUuid !== '' ? !courseRights : !assignment;
  const courseUndecided = asksCourse && !courseError && stillAsking;
  const mayEnter = isAdmin === true || mayEditCourse;

  const authorizeUser = useCallback(() => {
    if (loading || courseUndecided) {
      return; // Wait until the admin status and the rights to the course are determined
    }

    if (!isUserAuthenticated) {
      // Left undecided on purpose: the /login navigation is in flight, and a
      // signed-out visitor should not be told they lack permission on the way
      // out. The loading state below covers the gap.
      //
      // org can still be null here (its fetch is client-side and may not have
      // landed); getUriWithOrg tolerates an empty slug, dereferencing does not.
      router.push(getUriWithOrg(org?.slug ?? '', '/login'));
      return;
    }

    if (authorizationMode === 'page') {
      if (isAdminPath) {
        // No redirect on denial: pushing to /dash raced the render below, so the
        // message only flashed and the user never learned why.
        setIsAuthorized(mayEnter);
      } else {
        setIsAuthorized(true);
      }
    } else if (authorizationMode === 'component') {
      setIsAuthorized(isAdmin === true);
    }
  }, [loading, isUserAuthenticated, isAdmin, isAdminPath, mayEnter, courseUndecided, authorizationMode, router]);

  useEffect(() => {
    authorizeUser();
  }, [authorizeUser]);

  // The decision for the last page, yes or no, may still stand when a course lead walks on to another one.
  const outdated = isAdminPath && isUserAuthenticated && (courseUndecided || isAuthorized !== mayEnter);

  // Undecided counts as loading, but only in page mode — component mode renders
  // inline (the sidebar, the dashboard home), where a full-screen spinner in
  // place of the component would be worse than rendering nothing.
  if (loading || (authorizationMode === 'page' && isAuthorized === null) || (authorizationMode === 'page' && outdated)) {
    return (
      <div className="flex justify-center items-center h-screen">
        <PageLoading />
      </div>
    );
  }

  if (authorizationMode === 'page' && isAuthorized === false) {
    // 403 is what classifyError matches to the catalog's `permission` category,
    // which supplies the copy and the Home / sign out / report actions.
    return <ErrorUI error={(asksCourse && courseError) || { status: 403, message: 'admin_only' }} />;
  }

  return <>{isAuthorized && children}</>;
};

export default AdminAuthorization;
