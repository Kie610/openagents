'use client';

/**
 * U11-4 a speaker's avatar. No picture is stored for agents or people here, so it is the default:
 * initials on a colour picked from the name. The shape tells the kind apart (person = circle,
 * agent = rounded square, system = a bell), not the colour alone.
 */
import { Bell } from 'lucide-react';
import { avatarOf, type SpeakerKind } from '@/lib/oadev-ui/u11';

export function Avatar({ name, kind, size = 36 }: { name: string; kind: SpeakerKind; size?: number }) {
  const a = avatarOf(name, kind);
  return (
    <span className={`oaui-avatar ${kind}`} style={{ width: size, height: size, background: kind === 'system' ? undefined : a.color, fontSize: Math.round(size * 0.38) }}
      aria-hidden data-avatar={kind}>
      {kind === 'system' ? <Bell size={Math.round(size * 0.5)} /> : a.text}
    </span>
  );
}
