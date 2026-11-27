'use client';

/** The screens of U0b besides the conversation: home, overview, and the places later stages fill. */
import Link from 'next/link';
import { ot, type OtKey } from '@/lib/oadev-ui/i18n';
import { paths, type Section } from '@/lib/oadev-ui/routes';
import { sidebarChannels } from '@/lib/oadev-ui/client';
import { useShell } from './shell-context';
import { useSidebar } from './queries';
import { IssuesScreen } from './issues';
import { DocsScreen } from './docs';
import { TeamScreen } from './team';
import { WorkflowsScreen } from './workflows';
import { CloseProjectButton, ClosedBanner, RetroScreen } from './retro';
import { ChannelName } from './skel';

export function Placeholder({ title, stage }: { title: OtKey; stage: string }) {
  return (
    <div className="oaui-screen">
      <div className="oaui-center-head">{ot(title)}</div>
      <div className="oaui-empty">{ot('screen.later', { stage })}</div>
    </div>
  );
}

const SECTION_STAGE: Record<Section, { title: OtKey; stage: string }> = {
  tasks: { title: 'screen.tasks', stage: 'U1' },
  issues: { title: 'screen.issues', stage: 'U3' },
  docs: { title: 'screen.docs', stage: 'U5' },
  team: { title: 'screen.team', stage: 'U5' },
  workflows: { title: 'screen.workflows', stage: 'U5' },
  retro: { title: 'screen.retro', stage: 'U9' },
};

export function SectionScreen({ section, projectId }: { section: Section; projectId?: string }) {
  if (section === 'issues' && projectId) return <IssuesScreen pid={projectId} />;
  if (section === 'docs' && projectId) return <DocsScreen pid={projectId} />;
  if (section === 'team' && projectId) return <TeamScreen pid={projectId} />;
  if (section === 'workflows' && projectId) return <WorkflowsScreen pid={projectId} />;
  if (section === 'retro' && projectId) return <RetroScreen pid={projectId} />;
  const s = SECTION_STAGE[section];
  return <Placeholder title={s.title} stage={s.stage} />;
}

export function Overview({ projectId }: { projectId: string }) {
  const { ws } = useShell();
  const side = useSidebar(projectId);
  const s = side.data;
  const brief = s ? sidebarChannels(s).find((c) => c.brief) : undefined;
  return (
    <div className="oaui-screen">
      <div className="oaui-center-head">
        <span className="oaui-ellipsis">{s?.project.name ?? ot('screen.overview')}</span>
        {s && s.project.status !== 'archived' && <CloseProjectButton pid={projectId} name={s.project.name} status={s.project.status} />}
      </div>
      {s?.project.status === 'archived' && <ClosedBanner pid={projectId} />}
      {side.isError && <div className="oaui-empty">{ot('screen.notFound')}</div>}
      {s && (
        <div className="oaui-overview">
          <dl className="oaui-stats">
            <div><dt>{ot('overview.openTasks')}</dt><dd className="oaui-mono">{s.fixed.tasks.open}</dd></div>
            <div><dt>{ot('overview.stalled')}</dt><dd className={`oaui-mono${s.fixed.tasks.stalled ? ' warn' : ''}`}>{s.fixed.tasks.stalled}</dd></div>
            <div><dt>{ot('overview.docs')}</dt><dd className="oaui-mono">{s.fixed.docs}</dd></div>
            <div><dt>{ot('overview.members')}</dt><dd className="oaui-mono">{s.fixed.members}</dd></div>
          </dl>
          {brief && (
            <Link className="oaui-btn" href={paths.channel(ws, brief.name, projectId)}>
              #<ChannelName ch={brief} />{ot('overview.openBriefSuffix')}
            </Link>
          )}
        </div>
      )}
    </div>
  );
}
