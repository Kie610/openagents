/**
 * U17 (Kie 2026-11-29): links to things of this app show as something richer in a post.
 *
 * A link is read once into an AppLink (what it points to); the screen keeps one renderer per kind
 * (components/oadev-ui/link-cards.tsx), so tasks, projects, channels … join by adding a kind here and a renderer
 * there. Decided by Kie (both case A):
 *   - images: only this app's files show in place; an outside image (https://elsewhere/x.png) stays a link, so the
 *     reader's browser never calls a third party by itself;
 *   - a link alone on its line becomes a card; a link inside a sentence becomes a title chip and the sentence stays.
 */
import { parseScreen } from './routes';
import { parseMessageLink, type MessageLinkRef } from './u15';

export type AppLink =
  | { kind: 'doc'; projectId: string; doc: string }
  | { kind: 'knowledge'; id: string }
  | { kind: 'image'; fileId: string }
  | { kind: 'message'; ref: MessageLinkRef }
  | { kind: 'task'; projectId: string; taskId: string }
  | { kind: 'project'; projectId: string }
  | { kind: 'channel'; projectId: string | null; channel: string };

export interface LinkContext {
  /** this screen's origin (window.location.origin) */
  origin: string;
  /** the workspace on screen: links into another workspace stay plain links */
  ws: string;
  /** an app file's id when the href is one (markdownImageFileId, which knows the API's origin too) */
  fileId?: (href: string) => string | undefined;
}

/** What an href points to in this app, or null (an outside link, another workspace, a page with nothing to show). */
export function parseAppLink(href: string | undefined, ctx: LinkContext): AppLink | null {
  if (!href) return null;
  const file = ctx.fileId?.(href);
  if (file) return { kind: 'image', fileId: file };
  const message = parseMessageLink(href, ctx.origin, ctx.ws);
  if (message) return { kind: 'message', ref: message };
  let u: URL;
  try { u = new URL(href, ctx.origin); } catch { return null; }
  if (u.origin !== ctx.origin) return null;
  const s = parseScreen(u.pathname);
  if (!s || s.ws !== ctx.ws) return null;
  if (s.kind === 'doc' && s.projectId && s.itemId) return { kind: 'doc', projectId: s.projectId, doc: s.itemId };
  if (s.kind === 'knowledgeEntry' && s.itemId) return { kind: 'knowledge', id: s.itemId };
  if (s.kind === 'task' && s.projectId && s.taskId) return { kind: 'task', projectId: s.projectId, taskId: s.taskId };
  if (s.kind === 'conversation' && s.channel) return { kind: 'channel', projectId: s.projectId ?? null, channel: s.channel };
  if (s.kind === 'overview' && s.projectId) return { kind: 'project', projectId: s.projectId };
  return null;
}

export type BodySegment = { kind: 'text'; text: string } | { kind: 'card'; href: string; label: string | null };

const BARE = /^\s*<?(https?:\/\/\S+?)>?\s*$/;
const MD_LINK = /^\s*\[([^\]\n]*)\]\((\S+?)\)\s*$/;
const FENCE = /^\s*(```|~~~)/;

/**
 * The post's body cut at the lines that are an app link and nothing else (a bare URL or one Markdown link): those
 * become cards, the rest stays Markdown text. Lines in a code block are never cut. Images (![..](..)) stay in the
 * text: the Markdown image hook shows app files in place and leaves outside ones a link.
 */
export function splitLinkLines(content: string, isApp: (href: string) => boolean): BodySegment[] {
  const out: BodySegment[] = [];
  let buf: string[] = [];
  let fence: string | null = null;
  const flush = () => {
    const text = buf.join('\n');
    if (text.trim()) out.push({ kind: 'text', text });
    buf = [];
  };
  for (const line of content.split('\n')) {
    const f = line.match(FENCE);
    if (f) { fence = fence === null ? f[1] : (fence === f[1] ? null : fence); buf.push(line); continue; }
    if (fence === null) {
      const md = line.match(MD_LINK);
      const bare = md ? null : line.match(BARE);
      const href = md ? md[2] : bare?.[1];
      if (href && isApp(href)) {
        flush();
        out.push({ kind: 'card', href, label: md ? (md[1].trim() || null) : null });
        continue;
      }
    }
    buf.push(line);
  }
  flush();
  return out;
}

/** The first lines of a body for a card: Markdown marks removed, cut to about `max` characters. */
export function excerpt(body: string, max = 140): string {
  const plain = body
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+\.)\s+/gm, '')
    .replace(/[*_`~]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  return plain.length > max ? `${plain.slice(0, max).trimEnd()}…` : plain;
}
