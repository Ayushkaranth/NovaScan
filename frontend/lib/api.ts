import axios, { AxiosError, AxiosRequestConfig } from "axios";
import { jwtDecode } from "jwt-decode";

// "/api/v1" when Next.js proxies the backend (recommended: same-site cookies),
// or the backend's full URL when the browser calls it directly.
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

const TOKEN_KEY = "token";

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: { "Content-Type": "application/json" },
  // Sends the httpOnly refresh cookie to /auth/refresh and /auth/logout.
  withCredentials: true,
});

export const getToken = (): string | null =>
  typeof window === "undefined" ? null : localStorage.getItem(TOKEN_KEY);

export const setToken = (token: string) => {
  if (typeof window !== "undefined") localStorage.setItem(TOKEN_KEY, token);
};

export const clearToken = () => {
  if (typeof window !== "undefined") localStorage.removeItem(TOKEN_KEY);
};

export const getUserFromToken = () => {
  const token = getToken();
  if (!token) return null;
  try {
    // The access token is short-lived; an expired one is refreshed on the next request.
    return jwtDecode<any>(token);
  } catch {
    return null;
  }
};

/** Human-readable message from an API error (detail may be a string, object or list). */
export const errorMessage = (err: any, fallback = "Something went wrong. Try again."): string => {
  const detail = err?.response?.data?.detail;
  if (!detail) return err?.message && !err?.response ? "Can't reach NovaScan. Check your connection." : fallback;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d?.msg || String(d)).join(". ");
  return detail.message || fallback;
};

export const errorCode = (err: any): string | undefined => err?.response?.data?.detail?.code;

// One refresh at a time; concurrent 401s wait for the same promise.
let refreshing: Promise<string | null> | null = null;

export const refreshAccessToken = (): Promise<string | null> => {
  if (!refreshing) {
    refreshing = axios
      .post(`${API_BASE_URL}/auth/refresh`, {}, { withCredentials: true })
      .then((res) => {
        setToken(res.data.access_token);
        return res.data.access_token as string;
      })
      .catch(() => null)
      .finally(() => {
        setTimeout(() => (refreshing = null), 0);
      });
  }
  return refreshing;
};

const isAuthPage = () =>
  typeof window !== "undefined" &&
  (window.location.pathname.startsWith("/auth") || window.location.pathname.startsWith("/invite"));

export const redirectToLogin = () => {
  if (typeof window === "undefined" || isAuthPage()) return;
  const next = window.location.pathname + window.location.search;
  window.location.href = `/auth?next=${encodeURIComponent(next)}`;
};

export const logout = async () => {
  try {
    await api.post("/auth/logout");
  } catch {
    /* signing out locally is enough if the server is unreachable */
  }
  clearToken();
  window.location.href = "/auth";
};

api.interceptors.request.use((config) => {
  const token = getToken();
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as (AxiosRequestConfig & { _retried?: boolean }) | undefined;
    const status = error.response?.status;
    const url = original?.url || "";
    const isAuthCall = /\/auth\/(login|refresh|logout|register|google-login|mfa\/verify|sso\/)/.test(url);

    if (status === 401 && original && !original._retried && !isAuthCall) {
      original._retried = true;
      const token = await refreshAccessToken();
      if (token) {
        original.headers = { ...(original.headers || {}), Authorization: `Bearer ${token}` };
        return api(original);
      }
      clearToken();
      redirectToLogin();
    }

    if (status === 403 && errorCode(error) === "mfa_setup_required" && typeof window !== "undefined") {
      if (!window.location.pathname.startsWith("/dashboard/profile")) {
        window.location.href = "/dashboard/profile?mfa=required";
      }
    }
    return Promise.reject(error);
  }
);

export default api;
