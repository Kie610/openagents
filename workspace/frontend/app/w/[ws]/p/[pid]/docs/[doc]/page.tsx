'use client';

import { use } from 'react';
import { DocScreen } from '@/components/oadev-ui/docs';

export default function DocPage({ params }: { params: Promise<{ pid: string; doc: string }> }) {
  const { pid, doc } = use(params);
  return <DocScreen pid={decodeURIComponent(pid)} doc={decodeURIComponent(doc)} />;
}
