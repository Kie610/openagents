'use client';

import { use } from 'react';
import { notFound } from 'next/navigation';
import { SectionScreen } from '@/components/oadev-ui/screens';
import { isSection } from '@/lib/oadev-ui/routes';

export default function SectionPage({ params }: { params: Promise<{ section: string; pid: string }> }) {
  const { section, pid } = use(params);
  if (!isSection(section)) notFound();
  return <SectionScreen section={section} projectId={decodeURIComponent(pid)} />;
}
