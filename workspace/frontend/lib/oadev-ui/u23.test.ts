import { describe, expect, it } from 'vitest';
import { cardStep, waitingKey } from './u23';

describe('U23 the card step and whose turn it is', () => {
  it('offers the next step to the assignee only, and opens the panel for a report', () => {
    expect(cardStep(['accept', 'decline', 'edit_note'])).toEqual({ kind: 'run', action: 'accept' });
    expect(cardStep(['start', 'decline'])).toEqual({ kind: 'run', action: 'start' });
    expect(cardStep(['complete'])).toEqual({ kind: 'open', action: 'complete' });
    expect(cardStep(['reassign', 'delete'])).toBeNull();   // an owner looking at someone else's task
    expect(cardStep(undefined)).toBeNull();
  });
  it('names the assignee whose turn it is, never a role word', () => {
    expect(waitingKey({ actor: 'OAdev-gemini', action: 'accept' })).toEqual({ who: 'OAdev-gemini', action: 'accept' });
    expect(waitingKey({ actor: 'mia@acme.test', action: 'complete' })).toEqual({ who: 'mia@acme.test', action: 'complete' });
    expect(waitingKey({ actor: 'approver', action: 'approve_gate' })).toBeNull();
    expect(waitingKey({ actor: 'owner', action: 'rerequest' })).toBeNull();
    expect(waitingKey({ actor: null, action: 'accept' })).toBeNull();
    expect(waitingKey(null)).toBeNull();
  });
});
