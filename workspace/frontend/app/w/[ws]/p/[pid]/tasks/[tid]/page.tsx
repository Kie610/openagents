'use client';

import { use } from 'react';
import { TaskDetailScreen } from '@/components/oadev-ui/task-detail';

export default function TaskPage({ params }: { params: Promise<{ pid: string; tid: string }> }) {
  const { pid, tid } = use(params);
  return <TaskDetailScreen key={tid} pid={decodeURIComponent(pid)} tid={decodeURIComponent(tid)} />;
}
