'use client';

import { use } from 'react';
import { Overview } from '@/components/oadev-ui/screens';

export default function ProjectPage({ params }: { params: Promise<{ pid: string }> }) {
  const { pid } = use(params);
  return <Overview projectId={decodeURIComponent(pid)} />;
}
