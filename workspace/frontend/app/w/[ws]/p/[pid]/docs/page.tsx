'use client';

import { use } from 'react';
import { DocsScreen } from '@/components/oadev-ui/docs';

export default function DocsPage({ params }: { params: Promise<{ pid: string }> }) {
  const { pid } = use(params);
  return <DocsScreen pid={decodeURIComponent(pid)} />;
}
