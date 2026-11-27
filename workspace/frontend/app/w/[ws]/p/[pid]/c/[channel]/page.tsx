'use client';

import { use } from 'react';
import { Conversation } from '@/components/oadev-ui/conversation';

export default function ChannelPage({ params }: { params: Promise<{ channel: string; pid: string }> }) {
  const { channel, pid } = use(params);
  let name = channel;
  try { name = decodeURIComponent(channel); } catch { /* already decoded */ }
  return <Conversation key={name} channel={name} projectId={decodeURIComponent(pid)} />;
}
