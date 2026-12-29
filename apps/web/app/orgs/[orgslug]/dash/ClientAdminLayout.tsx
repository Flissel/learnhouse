'use client';
import DashLeftMenu from '@components/Dashboard/Menus/DashLeftMenu';
import DashMobileMenu from '@components/Dashboard/Menus/DashMobileMenu';
import OnboardingTracker from '@components/Dashboard/Onboarding/OnboardingTracker';
import WelcomeModal from '@components/Dashboard/Onboarding/WelcomeModal';
import DemoBanner from '@components/Objects/Demo/DemoBanner';
import AdminAuthorization from '@components/Security/AdminAuthorization'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import { SessionGate } from '@components/Contexts/LHSessionContext'
import { CommandPaletteProvider } from '@components/Dashboard/CommandPalette/CommandPaletteContext'
import CommandPalette from '@components/Dashboard/CommandPalette/CommandPalette'
import { UpgradeModalProvider } from '@components/Dashboard/Shared/PlanRestricted/UpgradeModalContext'
import React from 'react'
import { useMediaQuery } from 'usehooks-ts';

function ClientAdminLayout({
    children,
}: {
    children: React.ReactNode
    // Accepted (the server layout passes it) but unused here.
    params?: any
}) {
    const isMobile = useMediaQuery('(max-width: 1024px)')
    // A course lead without a role comes here for the editor of the course only: every entry of the
    // menus would turn them away, and the welcome is for whoever sets up the organization.
    const { isAdmin } = useAdminStatus()

    return (
        <SessionGate>
            <AdminAuthorization authorizationMode="page">
                <CommandPaletteProvider>
                    <UpgradeModalProvider>
                        {isAdmin && isMobile && <DashMobileMenu />}
                        {/* Built-in page translation (Chrome/Edge/Firefox) swaps text
                            nodes out from under React. On the editor — where nodes are
                            constantly inserted and moved — that desyncs the two trees
                            and the next render dies on "insertBefore ... not a child of
                            this node", taking the whole page with it. The dashboard is
                            already translated by i18n, so opting it out costs nothing.
                            Public course pages stay translatable. */}
                        <div translate="no" className="notranslate flex flex-col lg:flex-row">
                            {isAdmin && !isMobile && <DashLeftMenu />}
                            <div className="flex flex-col w-full min-w-0 relative isolate pb-24 lg:pb-0">
                                {/* Renders nothing outside the demo organization. */}
                                <DemoBanner />
                                {children}
                                {isAdmin && <OnboardingTracker />}
                            </div>
                            {isAdmin && <WelcomeModal />}
                            {isAdmin && <CommandPalette />}
                        </div>
                    </UpgradeModalProvider>
                </CommandPaletteProvider>
            </AdminAuthorization>
        </SessionGate>
    )
}

export default ClientAdminLayout
