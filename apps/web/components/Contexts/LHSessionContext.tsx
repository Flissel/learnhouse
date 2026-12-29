'use client'
import PageLoading from '@components/Objects/Loaders/PageLoading';
import { useAuth, useSession, UseSessionReturn } from '@components/Contexts/AuthContext';
import { personDesZugangs } from '@/lib/auth/person'
import React, { useContext, createContext, useState } from 'react'

export const SessionContext = createContext<UseSessionReturn | null>(null)

/**
 * Provides session context to all children. Does NOT block rendering —
 * children receive session data (including loading state) and decide
 * how to handle it themselves.
 */
function LHSessionProvider({ children }: { children: React.ReactNode }) {
    const session = useSession();

    return (
        <SessionContext.Provider value={session}>
            {children}
        </SessionContext.Provider>
    )
}

/**
 * Blocks rendering with a loading spinner until the session is ready.
 * Wrap page layouts that need guaranteed session data before rendering.
 * Pages with custom skeletons (like the editor) should NOT use this.
 */
export function SessionGate({ children, fallback }: { children: React.ReactNode; fallback?: React.ReactNode }) {
    const session = useContext(SessionContext)

    if (session && session.status === 'loading') {
        return fallback ? <>{fallback}</> : <PageLoading />
    }

    return <>{children}</>
}

export function useLHSession() {
    return useContext(SessionContext)
}

/** Whose data a cache entry holds. */
export type Person = number | 'anon'

/**
 * The person the session's access token belongs to, undefined while that is not settled. Taken from
 * the session data, not its status: after a transient failure the status alone falls back to
 * 'unauthenticated' while the token of the person is still there and in use.
 */
export function usePerson(): Person | undefined {
    const session = useLHSession()

    if (session?.data) return session.data.user?.id
    return session?.status === 'unauthenticated' ? 'anon' : undefined
}

/**
 * For views that may hold unsaved text: signed out, they keep the person they were opened for, so
 * their query key and with it their content stay. Ask only while this equals `usePerson()`; without
 * an access token the answer would be filed under the wrong name. `KontoWechsel` closes the view
 * when somebody else signs in.
 */
export function usePersonDerAnsicht(): Person | undefined {
    const person = usePerson()
    const [zuletzt, setZuletzt] = useState(person)

    if (typeof person === 'number') {
        if (person !== zuletzt) setZuletzt(person)
        return person
    }
    return typeof zuletzt === 'number' ? zuletzt : person
}

/**
 * The access token to save an open view with. The view belongs to whoever the first token seen here
 * names, for as long as it is open: a newer token of the same person takes over, one that names
 * somebody else or nobody never counts, whoever the session shows by then. While the two tokens
 * at hand name different people, nothing is settled: the view waits to be bound, and one that is
 * bound gets no token, since a request refused for one person would be repeated for the other. It
 * goes by the tokens because the profile may arrive late or not at all. Call it where the view is
 * opened, before anything can be typed.
 */
export function useTokenDerAnsicht(): string | undefined {
    const { accessToken } = useAuth()
    const ausSitzung = useLHSession()?.data?.tokens?.access_token
    // null: a token that names nobody
    const [inhaber, setInhaber] = useState<string | null>()
    const genannt = [accessToken, ausSitzung].filter(Boolean).map((token) => personDesZugangs(token) ?? null)
    const person = genannt.every((name) => name === genannt[0]) ? genannt[0] : undefined

    if (inhaber === undefined && person !== undefined) setInhaber(person)
    return inhaber && person === inhaber ? accessToken || ausSitzung : undefined
}

export default LHSessionProvider
