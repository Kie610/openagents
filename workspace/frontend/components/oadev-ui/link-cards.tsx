'use client';

/**
 * U17: the renderers of in-app links (lib/oadev-ui/u17.ts reads what a link points to).
 * One renderer per kind: a card (the link alone on its line) and a title chip (a link inside a sentence).
 * Something the reader may not see (403 / 404) or that fails to load stays the plain link it was.
 */
import Link from 'next/link';
import { useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { BookOpen, FileText, Folder, Hash, ImageOff, ListChecks, MessageSquareQuote } from 'lucide-react';
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog';
import { AuthenticatedImage } from '@/components/files/authenticated-image';
import { MarkdownContent } from '@/components/chat/markdown-content';
import { markdownImageFileId } from '@/components/chat/markdown-image';
import { getApiBaseUrl } from '@/lib/api-base';
import { getDoc, getKnowledge, getTask } from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { qk } from '@/lib/oadev-ui/keys';
import { paths } from '@/lib/oadev-ui/routes';
import { excerpt, parseAppLink, type AppLink, type LinkContext } from '@/lib/oadev-ui/u17';
import { useProjects } from './queries';
import { useShell } from './shell-context';

const FILE_PATH = /^\/v1\/files\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/?$/i;

/** An app file's id: on this page's origin (as upstream reads it) or on the API's (the trial serves the API apart). */
export function appFileId(href: string): string | undefined {
  const own = markdownImageFileId(href);
  if (own) return own;
  try {
    const api = new URL(getApiBaseUrl());
    const u = new URL(href);
    return u.origin === api.origin ? u.pathname.match(FILE_PATH)?.[1] : undefined;
  } catch { return undefined; }
}

/** The link reading of this screen (origin, workspace, the app's files). */
export function useLinkContext(): LinkContext {
  const { ws } = useShell();
  return useMemo(() => ({ origin: typeof window === 'undefined' ? '' : window.location.origin, ws, fileId: appFileId }), [ws]);
}

/** The Markdown hooks: an in-app link inside a sentence is a title chip; an outside image stays a link (Kie: A). */
export function useLinkHooks() {
  const ctx = useLinkContext();
  return useMemo(() => ({
    renderLink: (href: string | undefined, children: ReactNode) => {
      const link = parseAppLink(href, ctx);
      return link && href ? <LinkChip link={link} href={href}>{children}</LinkChip> : undefined;
    },
    renderImage: (src: string | undefined, alt: string | undefined) => {
      const own = src ? appFileId(src) : undefined;
      if (!src) return undefined;
      if (own) return <AuthenticatedImage fileId={own} alt={alt} className="max-w-full h-auto rounded-md" />;   // the app's own files, in place
      return <a href={src} target="_blank" rel="noopener noreferrer" className="oaui-outside-image" data-outside-image title={ot('link.outsideImage')}>
        <ImageOff size={13} aria-hidden />{alt || src}</a>;
    },
  }), [ctx]);
}

function useDocLink(doc: string, pid: string, enabled = true) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.doc(scope, pid, doc, 'current'), queryFn: () => getDoc(doc), enabled, retry: false, staleTime: 60_000 });
}
function useKnowledgeLink(id: string, enabled = true) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.knowledgeEntry(scope, id), queryFn: () => getKnowledge(id), enabled, retry: false, staleTime: 60_000 });
}
function useTaskLink(pid: string, tid: string, enabled = true) {
  const { scope } = useShell();
  return useQuery({ queryKey: qk.task(scope, pid, tid), queryFn: () => getTask(pid, tid), enabled, retry: false, staleTime: 60_000 });
}

/** The in-app path of a link (an app link opens here, not in a new tab). */
function inApp(href: string): string {
  try { const u = new URL(href, window.location.origin); return `${u.pathname}${u.search}`; } catch { return href; }
}

function Plain({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} target="_blank" rel="noopener noreferrer" className="text-primary underline underline-offset-2">{children}</a>;
}

// ------------------------------------------------------------------ chips (inside a sentence)

export function LinkChip({ link, href, children }: { link: AppLink; href: string; children: ReactNode }) {
  switch (link.kind) {
    case 'doc': return <DocChip link={link} href={href}>{children}</DocChip>;
    case 'knowledge': return <KnowledgeChip link={link} href={href}>{children}</KnowledgeChip>;
    case 'task': return <TaskChip link={link} href={href}>{children}</TaskChip>;
    case 'project': return <ProjectChip link={link} href={href}>{children}</ProjectChip>;
    case 'channel': return <Chip href={href} icon={<Hash size={12} aria-hidden />} kind="channel">{link.channel}</Chip>;
    case 'message': return <Chip href={href} icon={<MessageSquareQuote size={12} aria-hidden />} kind="message">{ot('link.message')}</Chip>;
    case 'image': return <Plain href={href}>{children}</Plain>;   // an image link inside a sentence: a link (the card is on its own line)
  }
}

function Chip({ href, icon, kind, children }: { href: string; icon: ReactNode; kind: string; children: ReactNode }) {
  return <Link href={inApp(href)} className="oaui-linkchip" data-link-chip={kind}>{icon}<span className="oaui-ellipsis">{children}</span></Link>;
}

function DocChip({ link, href, children }: { link: Extract<AppLink, { kind: 'doc' }>; href: string; children: ReactNode }) {
  const q = useDocLink(link.doc, link.projectId);
  if (q.isError) return <Plain href={href}>{children}</Plain>;
  return <Chip href={href} icon={<FileText size={12} aria-hidden />} kind="doc">{q.data?.doc.title ?? children}</Chip>;
}
function KnowledgeChip({ link, href, children }: { link: Extract<AppLink, { kind: 'knowledge' }>; href: string; children: ReactNode }) {
  const q = useKnowledgeLink(link.id);
  if (q.isError) return <Plain href={href}>{children}</Plain>;
  return <Chip href={href} icon={<BookOpen size={12} aria-hidden />} kind="knowledge">{q.data?.title ?? children}</Chip>;
}
function TaskChip({ link, href, children }: { link: Extract<AppLink, { kind: 'task' }>; href: string; children: ReactNode }) {
  const q = useTaskLink(link.projectId, link.taskId);
  if (q.isError) return <Plain href={href}>{children}</Plain>;
  return <Chip href={href} icon={<ListChecks size={12} aria-hidden />} kind="task">{q.data?.task.title ?? children}</Chip>;
}
function ProjectChip({ link, href, children }: { link: Extract<AppLink, { kind: 'project' }>; href: string; children: ReactNode }) {
  const p = useProjects().data?.find((x) => x.id === link.projectId);
  return <Chip href={href} icon={<Folder size={12} aria-hidden />} kind="project">{p?.name ?? children}</Chip>;
}

// ------------------------------------------------------------------ cards (a link alone on its line)

export function LinkCard({ link, href, label }: { link: AppLink; href: string; label: string | null }) {
  const text = label || href;
  switch (link.kind) {
    case 'doc': return <DocCard link={link} href={href} label={text} />;
    case 'knowledge': return <KnowledgeCard link={link} href={href} label={text} />;
    case 'image': return <ImageCard link={link} href={href} label={text} />;
    // the later kinds: a chip on its own line until they get a card of their own
    default: return <p className="oaui-linkline" data-link-line={link.kind}><LinkChip link={link} href={href}>{text}</LinkChip></p>;
  }
}

function CardShell({ kind, icon, title, meta, body, onOpen, href }: {
  kind: string; icon: ReactNode; title: string; meta: string; body: string; onOpen: () => void; href: string;
}) {
  return (
    <div className="oaui-linkcard" data-link-card={kind}>
      <button type="button" className="oaui-linkcard-main" onClick={onOpen} data-link-preview>
        <span className="oaui-linkcard-head">{icon}<span className="oaui-ellipsis oaui-linkcard-title">{title}</span></span>
        {meta && <span className="oaui-linkcard-meta">{meta}</span>}
        {body && <span className="oaui-linkcard-body">{body}</span>}
      </button>
      <Link href={inApp(href)} className="oaui-link oaui-linkcard-open" data-link-open>{ot('docs.open')}</Link>
    </div>
  );
}

function Preview({ title, href, body, onClose }: { title: string; href: string; body: string; onClose: () => void }) {
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="oaui oaui-dialog oaui-dialog-wide" data-dialog="link-preview">
        <DialogTitle>{title}</DialogTitle>
        <article className="oaui-doc-body oaui-linkpreview"><MarkdownContent content={body} agentNames={[]} /></article>
        <div className="oaui-dialog-foot">
          <Link href={inApp(href)} className="oaui-btn" onClick={onClose} data-link-preview-open>{ot('docs.open')}</Link>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function DocCard({ link, href, label }: { link: Extract<AppLink, { kind: 'doc' }>; href: string; label: string }) {
  const q = useDocLink(link.doc, link.projectId);
  const [open, setOpen] = useState(false);
  if (q.isError) return <p className="oaui-linkline"><Plain href={href}>{label}</Plain></p>;
  const d = q.data;
  const meta = d ? [ot(d.doc.kind === 'instruction' ? 'docs.kind.instruction' : 'docs.kind.reference'), `v${d.doc.current_version}`,
    d.doc.status === 'archived' ? ot('link.archived') : d.doc.superseded_by ? ot('link.superseded') : ''].filter(Boolean).join(' · ') : '';
  return (
    <>
      <CardShell kind="doc" icon={<FileText size={14} aria-hidden />} title={d?.doc.title ?? label} meta={meta} body={d ? excerpt(d.body) : ''}
        onOpen={() => setOpen(true)} href={href} />
      {open && d && <Preview title={d.doc.title} href={href} body={d.body} onClose={() => setOpen(false)} />}
    </>
  );
}

function KnowledgeCard({ link, href, label }: { link: Extract<AppLink, { kind: 'knowledge' }>; href: string; label: string }) {
  const q = useKnowledgeLink(link.id);
  const [open, setOpen] = useState(false);
  if (q.isError) return <p className="oaui-linkline"><Plain href={href}>{label}</Plain></p>;
  const e = q.data;
  return (
    <>
      <CardShell kind="knowledge" icon={<BookOpen size={14} aria-hidden />} title={e?.title ?? label} meta={e ? `${ot('link.knowledge')}${e.folder_path ? ` · ${e.folder_path}` : ''}` : ''}
        body={e ? (e.description || excerpt(e.content ?? '')) : ''} onOpen={() => setOpen(true)} href={href} />
      {open && e && <Preview title={e.title} href={href} body={e.content ?? ''} onClose={() => setOpen(false)} />}
    </>
  );
}

/** An app file shown in place, as a pasted image looks (the attachments' thumbnail); not an image = the link. */
function ImageCard({ link, href, label }: { link: Extract<AppLink, { kind: 'image' }>; href: string; label: string }) {
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  if (failed) return <p className="oaui-linkline"><Plain href={href}>{label}</Plain></p>;
  return (
    <>
      <div className="oaui-attachments" data-link-card="image">
        <button type="button" className="oaui-attach-image" onClick={() => setOpen(true)} title={label}>
          <AuthenticatedImage fileId={link.fileId} alt={label} thumbnail onUnavailable={() => setFailed(true)} />
        </button>
      </div>
      {open && (
        <Dialog open onOpenChange={(o) => { if (!o) setOpen(false); }}>
          <DialogContent className="oaui oaui-dialog oaui-dialog-wide" data-dialog="image-preview">
            <DialogTitle>{label}</DialogTitle>
            <AuthenticatedImage fileId={link.fileId} alt={label} className="oaui-image-full" />
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
