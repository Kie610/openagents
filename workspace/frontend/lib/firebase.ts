import { initializeApp, getApps, getApp } from 'firebase/app';
import {
  getAuth,
  GoogleAuthProvider,
  signInWithPopup,
  signInWithCustomToken,
  signOut,
  onAuthStateChanged,
  onIdTokenChanged,
  type User,
} from 'firebase/auth';

// OAdev fork, prototype 12 (method B): our own Firebase project, not the hosted openagentsweb one.
// Public web identifiers, not secrets. The backend must trust the same project (FIREBASE_PROJECT_ID).
const firebaseConfig = {
  apiKey: 'AIzaSyBWja4tjY2jE1x6SLASPazuwB3GABciq44',
  authDomain: 'kie-openagents.firebaseapp.com',
  projectId: 'kie-openagents',
  storageBucket: 'kie-openagents.firebasestorage.app',
  messagingSenderId: '519066844396',
  appId: '1:519066844396:web:e41a5ffe7b049039e779c9'
};

const app = !getApps().length ? initializeApp(firebaseConfig) : getApp();
const auth = getAuth(app);

const googleProvider = new GoogleAuthProvider();
googleProvider.setCustomParameters({ prompt: 'select_account' });

export async function signInWithGoogle() {
  const result = await signInWithPopup(auth, googleProvider);
  return result.user;
}

/**
 * Sign in with a Firebase custom token minted by the openagents.org backend
 * (POST /v1/auth/workspace-handoff). Establishes a native, self-refreshing
 * Firebase session on this origin — the workspace app can't inherit the
 * openagents.org session because Firebase persists auth per-origin.
 */
export async function signInWithCustomTokenValue(customToken: string) {
  const result = await signInWithCustomToken(auth, customToken);
  return result.user;
}

export async function signOutUser() {
  await signOut(auth);
}

export function onAuthChange(callback: (user: User | null) => void) {
  return onAuthStateChanged(auth, callback);
}

/**
 * Like onAuthChange, but also fires whenever the SDK refreshes the ID token
 * (hourly while the page is open). Use this for anything that sends the token:
 * a token captured once at sign-in expires after an hour, and since Workspace
 * v1.1 the backend rejects writes that carry an expired identity rather than
 * falling back to the workspace token.
 */
export function onIdTokenChange(callback: (user: User | null) => void) {
  return onIdTokenChanged(auth, callback);
}

/** The current ID token, refreshed by the SDK if it has expired. `force`
 *  mints a new one regardless (used after the server rejected the old one). */
export async function getFreshIdToken(force = false): Promise<string | null> {
  const user = auth.currentUser;
  if (!user) return null;
  return user.getIdToken(force);
}

export async function getIdToken(): Promise<string | null> {
  const user = auth.currentUser;
  if (!user) return null;
  return user.getIdToken(true);
}

/**
 * Resolve the user's email. Real Firebase accounts (Google/GitHub) expose it as
 * `user.email`; users signed in via a custom token (the email/password handoff)
 * carry it only as an `email` custom claim on the ID token, so fall back to that.
 */
export async function getResolvedEmail(): Promise<string> {
  const user = auth.currentUser;
  if (!user) return '';
  if (user.email) return user.email;
  try {
    const res = await user.getIdTokenResult();
    return (res.claims.email as string) || '';
  } catch {
    return '';
  }
}

export { auth };
