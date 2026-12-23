// Where the API is. Empty, the default, means the same origin as this page:
// the app serves the built frontend itself, and `npm run dev` proxies to it.
// Set VITE_API_URL only when the frontend is hosted apart from the API.
export const API_ORIGIN = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");

/** A full page navigation, not a fetch: it redirects to Google. */
export const LOGIN_URL = `${API_ORIGIN}/auth/login`;
