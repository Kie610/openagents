'use client';

import { use } from 'react';
import { KnowledgeEntryScreen } from '@/components/oadev-ui/docs';

export default function KnowledgeEntryPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <KnowledgeEntryScreen id={decodeURIComponent(id)} />;
}
