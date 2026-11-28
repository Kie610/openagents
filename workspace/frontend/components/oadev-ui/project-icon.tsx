'use client';

/** U11-5 a project's icon: its emoji on its colour, else the name's initials on a colour from the name. */
import { projectIcon, type ProjectIcon as Icon } from '@/lib/oadev-ui/u11';

export function ProjectIcon({ name, icon, size = 48 }: { name: string; icon?: Icon | null; size?: number }) {
  const p = projectIcon(name, icon);
  return (
    <span className="oaui-picon" style={{ width: size, height: size, background: p.color, fontSize: p.emoji ? Math.round(size * 0.5) : Math.round(size * 0.3) }}
      data-project-icon={p.emoji ? 'emoji' : 'initials'} aria-hidden>
      {p.emoji ?? p.text}
    </span>
  );
}
