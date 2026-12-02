/**
 * OAuth 2.0 Authorization Code + PKCE (S256) client for PingFederate / local Keycloak SSO.
 */

import { apiRequest, setToken } from "./api";
import type { AuthConfig, User } from "./types";

const PKCE_KEY = "optimus_oauth_pkce_v1";
const ID_TOKEN_KEY = "optimus_oauth_id_token_v1";
let pendingCallbackPromise: Promise<OAuthExchangeResult | null> | null = null;

interface StoredPkce {
  verifier: string;
  state: string;
  redirectUri: string;
}

export interface OAuthExchangeResult {
  access_token: string;
  id_token: string;
  token_type: string;
  user: User;
  synced_teams: { team: string; role: string; cn_group: string }[];
}

function toBase64Url(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function randomBase64Url(byteLen = 48): string {
  const buf = new Uint8Array(byteLen);
  crypto.getRandomValues(buf);
  return toBase64Url(buf);
}

async function sha256Base64Url(input: string): Promise<string> {
  const data = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return toBase64Url(new Uint8Array(digest));
}

export function getStoredIdToken(): string | null {
  try {
    return sessionStorage.getItem(ID_TOKEN_KEY);
  } catch {
    return null;
  }
}

export function clearStoredIdToken(): void {
  try {
    sessionStorage.removeItem(ID_TOKEN_KEY);
    sessionStorage.removeItem(PKCE_KEY);
  } catch {
    // ignore storage errors
  }
}

export async function startOAuthLogin(config: AuthConfig): Promise<void> {
  if (!config.oauth_authorize_url || !config.oauth_client_id) {
    throw new Error("OAuth 2.0 SSO is not configured on the backend.");
  }
  const verifier = randomBase64Url(48);
  const challenge = await sha256Base64Url(verifier);
  const state = randomBase64Url(24);
  const redirectUri = `${window.location.origin}/`;

  const stored: StoredPkce = { verifier, state, redirectUri };
  sessionStorage.setItem(PKCE_KEY, JSON.stringify(stored));

  const params = new URLSearchParams({
    response_type: "code",
    client_id: config.oauth_client_id,
    redirect_uri: redirectUri,
    scope: config.oauth_scope || "openid profile email",
    state,
    code_challenge: challenge,
    code_challenge_method: "S256",
  });
  window.location.assign(`${config.oauth_authorize_url}?${params.toString()}`);
}

export function hasOAuthCallbackParams(): boolean {
  if (pendingCallbackPromise) return true;
  const params = new URLSearchParams(window.location.search);
  return params.has("code") || params.has("error");
}

export function completeOAuthCallback(): Promise<OAuthExchangeResult | null> {
  if (pendingCallbackPromise) return pendingCallbackPromise;

  const params = new URLSearchParams(window.location.search);
  const oauthError = params.get("error");
  const code = params.get("code");
  const returnedState = params.get("state");

  if (!oauthError && !code) return Promise.resolve(null);

  // Clean callback params from the browser URL immediately
  window.history.replaceState({}, document.title, window.location.pathname);

  pendingCallbackPromise = (async () => {
    try {
      if (oauthError) {
        const desc = params.get("error_description") || oauthError;
        sessionStorage.removeItem(PKCE_KEY);
        throw new Error(`SSO sign-in error: ${desc}`);
      }

      const raw = sessionStorage.getItem(PKCE_KEY);
      sessionStorage.removeItem(PKCE_KEY);
      if (!raw) {
        throw new Error("OAuth 2.0 session expired. Please click Sign in with PingFederate SSO again.");
      }

      const stored = JSON.parse(raw) as StoredPkce;
      if (!returnedState || returnedState !== stored.state) {
        throw new Error("OAuth 2.0 state mismatch. Please retry SSO sign-in.");
      }

      const result = await apiRequest<OAuthExchangeResult>("POST", "/api/auth/oauth/exchange", {
        code,
        code_verifier: stored.verifier,
        redirect_uri: stored.redirectUri,
      });
      setToken(result.access_token);
      if (result.id_token) {
        sessionStorage.setItem(ID_TOKEN_KEY, result.id_token);
      }
      return result;
    } finally {
      setTimeout(() => {
        pendingCallbackPromise = null;
      }, 0);
    }
  })();

  return pendingCallbackPromise;
}
