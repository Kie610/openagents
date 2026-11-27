'use client';

import { use } from 'react';
import { notFound } from 'next/navigation';
import { SettingsScreen } from '@/components/oadev-ui/settings';
import { SETTINGS, type SettingsSection } from '@/lib/oadev-ui/routes';

export default function SettingsSectionPage({ params }: { params: Promise<{ section: string }> }) {
  const { section } = use(params);
  if (!(SETTINGS as readonly string[]).includes(section)) notFound();
  return <SettingsScreen section={section as SettingsSection} />;
}
