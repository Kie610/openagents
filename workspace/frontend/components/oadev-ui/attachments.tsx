'use client';

/**
 * U12-2 files in the conversation. A post shows its images as thumbnails (fetched with the session's
 * credentials) and other files as chips that download; the composer lists the files about to be sent,
 * each removable, with its upload progress.
 */
import { Download, FileText, Paperclip, X } from 'lucide-react';
import { toast } from 'sonner';
import { AuthenticatedImage } from '@/components/files/authenticated-image';
import { attachmentName, downloadAttachment, type PostAttachment } from '@/lib/oadev-ui/client';
import { ot } from '@/lib/oadev-ui/i18n';
import { errorText } from './task-actions';

const isImage = (a: { contentType: string; filename: string }) => a.contentType.startsWith('image/') || /\.(png|jpe?g|gif|webp|svg)$/i.test(a.filename);

export function PostAttachments({ items }: { items: PostAttachment[] }) {
  if (!items.length) return null;
  const get = (a: PostAttachment) => downloadAttachment(a).catch((e) => toast.error(ot('dialog.failed', { why: errorText(e) })));
  return (
    <div className="oaui-attachments" data-attachments>
      {items.map((a) => isImage(a) ? (
        <button key={a.fileId} type="button" className="oaui-attach-image" onClick={() => void get(a)} title={ot('attach.download', { name: attachmentName(a.filename) })} data-attachment={attachmentName(a.filename)}>
          <AuthenticatedImage fileId={a.fileId} alt={attachmentName(a.filename)} thumbnail />
        </button>
      ) : (
        <button key={a.fileId} type="button" className="oaui-attach-file" onClick={() => void get(a)} title={ot('attach.download', { name: attachmentName(a.filename) })} data-attachment={attachmentName(a.filename)}>
          <FileText size={16} aria-hidden /><span className="oaui-ellipsis">{attachmentName(a.filename)}</span><Download size={14} aria-hidden />
        </button>
      ))}
    </div>
  );
}

export interface PendingFile { id: string; file: File; progress: number | null; error?: boolean }

export function PendingFiles({ files, onRemove, busy }: { files: PendingFile[]; onRemove: (id: string) => void; busy: boolean }) {
  if (!files.length) return null;
  return (
    <ul className="oaui-pending-files" aria-label={ot('attach.pending')} data-pending-files>
      {files.map((f) => (
        <li key={f.id} className={f.error ? 'error' : ''} data-pending-file={f.file.name}>
          <Paperclip size={13} aria-hidden />
          <span className="oaui-ellipsis">{f.file.name}</span>
          <span className="oaui-mono oaui-muted">{f.progress !== null && busy ? `${Math.round(f.progress * 100)}%` : sizeOf(f.file.size)}</span>
          {!busy && <button type="button" className="oaui-icon" onClick={() => onRemove(f.id)} aria-label={ot('attach.remove', { name: f.file.name })}><X size={13} /></button>}
        </li>
      ))}
    </ul>
  );
}

export function sizeOf(n: number): string {
  return n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${(n / 1024).toFixed(0)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
}
