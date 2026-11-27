'use client';

import { use } from 'react';
import { TasksBoard } from '@/components/oadev-ui/tasks-board';

export default function TasksPage({ params }: { params: Promise<{ pid: string }> }) {
  const { pid } = use(params);
  return <TasksBoard pid={decodeURIComponent(pid)} />;
}
