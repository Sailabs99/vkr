import { Icon } from "./icon";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";

export type User = { id: number; username: string; email: string | null; login: string; created: number | null };
export type Settings = { weights: Record<string, number>; max_price: number | null; required: string[] };
export type Scenario = {
  id: number; name: string; settings: Settings; districts: string[];
  version: string; created: number; updated: number;
};
type Library = {
  favorites: string[];
  scenarios: Scenario[];
  dialogs: { id: number; title: string; updated: number }[];
};
const empty: Library = { favorites: [], scenarios: [], dialogs: [] };
export const date = (timestamp: number) => new Date(timestamp * 1000).toLocaleDateString("ru-RU");
export const errorText = (reason: unknown) => reason instanceof Error ? reason.message : "Ошибка запроса";

function useSession() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [library, setLibrary] = useState(empty);
  const [notice, setNotice] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const current = useRef<number | null>(null);
  const sequence = useRef(0);

  function changeUser(next: User | null) {
    if (current.current !== next?.id) {
      current.current = next?.id ?? null;
      setLibrary(empty);
      setNotice("");
      sequence.current++;
    }
    setUser(next);
  }
  async function request<T>(path: string, method = "GET", body?: unknown, uid = user?.id ?? 0): Promise<T> {
    const response = await fetch("/api/auth/" + path, {
      method, cache: "no-store",
      headers: { "Content-Type": "application/json", "X-VKR-Request": "1", "X-VKR-User": String(uid) },
      body: body === undefined ? undefined : JSON.stringify(body)
    });
    const result = await response.json();
    if (!response.ok) {
      if (response.status === 401 && path !== "login" && current.current === uid) changeUser(null);
      throw new Error(result.detail || "Не удалось выполнить запрос.");
    }
    return result;
  }
  async function refresh(uid = user?.id) {
    if (!uid) return;
    const seq = ++sequence.current;
    const records = await request<Library>("library", "GET", undefined, uid);
    if (seq === sequence.current && current.current === uid) setLibrary(records);
  }
  useEffect(() => {
    let active = true;
    async function sync() {
      const before = current.current;
      try {
        const result = await request<{user: User | null}>("me");
        if (!active || current.current !== before) return;
        changeUser(result.user);
        if (result.user) await refresh(result.user.id);
      } catch (reason) {
        if (active) setNotice(errorText(reason));
      } finally {
        if (active) setLoading(false);
      }
    }
    void sync();
    window.addEventListener("focus", sync);
    return () => { active = false; window.removeEventListener("focus", sync); };
  }, []);
  function login() { dialog.current?.showModal(); }
  return { user, changeUser, loading, library, refresh, request, dialog, login, notice, setNotice };
}

const Session = createContext<ReturnType<typeof useSession> | null>(null);
export function AccountProvider({ children }: { children: ReactNode }) {
  const session = useSession();
  return <Session.Provider value={session}>{children}</Session.Provider>;
}
export const useAccount = () => useContext(Session)!;

export function Favorite({ id, name }: { id: string; name: string }) {
  const { user, library, request, refresh, login, setNotice } = useAccount();
  const [busy, setBusy] = useState(false);
  const chosen = library.favorites.includes(id);
  const label = chosen ? "Убрать из избранного" : "В избранное";
  async function toggle() {
    if (!user) return login();
    setBusy(true);
    try {
      await request("favorites/" + id, chosen ? "DELETE" : "PUT");
      await refresh();
    } catch (reason) { setNotice(errorText(reason)); }
    finally { setBusy(false); }
  }
  return <button className="favorite" title={label} aria-label={`${label} · ${name}`}
    aria-pressed={chosen} disabled={busy} onClick={toggle}><Icon name="star" /></button>;
}
