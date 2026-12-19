import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

type User = { username: string };
type AuthResponse = { user: User | null };
type Api = <T>(url: string, options?: RequestInit) => Promise<T>;

export function Profile({ api }: { api: Api }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api<AuthResponse>("/api/auth/me", { signal: controller.signal })
      .then(result => setUser(result.user))
      .catch(() => {
        if (!controller.signal.aborted) setError("Не удалось загрузить профиль.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [api]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = form.get("password");
    if (mode === "register" && password !== form.get("confirmation")) {
      setError("Пароли не совпадают.");
      return;
    }
    setError("");
    setBusy(true);
    try {
      const { user: signedIn } = await api<AuthResponse>(`/api/auth/${mode}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: form.get("username"), password })
      });
      setUser(signedIn);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось войти.");
    } finally {
      setBusy(false);
    }
  }

  async function signOut() {
    setBusy(true);
    setError("");
    try {
      await api<AuthResponse>("/api/auth/logout", { method: "POST" });
      setUser(null);
      setMode("login");
      dialog.current?.close();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось выйти.");
    } finally {
      setBusy(false);
    }
  }

  return <>
    <button type="button" className="profile-trigger" aria-haspopup="dialog" disabled={loading}
      onClick={() => { setError(""); setMode("login"); dialog.current?.showModal(); }}>
      {user ? "Профиль" : "Войти"}
    </button>
    <dialog ref={dialog} className="profile-dialog" aria-labelledby="profile-title"
      onClose={() => dialog.current?.querySelector("form")?.reset()}
      onCancel={event => { if (busy) event.preventDefault(); }}>
      <div className="heading">
        <h2 id="profile-title">{user ? "Профиль" : mode === "login" ? "Вход" : "Регистрация"}</h2>
        <button type="button" className="link" disabled={busy} onClick={() => dialog.current?.close()}>Закрыть</button>
      </div>
      {user ? <div className="profile-account">
        <dl><dt>Логин</dt><dd>{user.username}</dd></dl>
        <button type="button" className="primary" disabled={busy} onClick={signOut}>
          {busy ? "Выходим…" : "Выйти"}
        </button>
      </div> : <>
        <p className="hint">Карта и рейтинг доступны без аккаунта.</p>
        <form className="profile-form" key={mode} onSubmit={submit}>
          <fieldset disabled={busy}>
            <label htmlFor="profile-username">Логин</label>
            <input id="profile-username" name="username" autoComplete="username"
              autoCapitalize="none" spellCheck={false} minLength={3} maxLength={32} required />
            {mode === "register" && <p className="hint">От 3 до 32 букв, цифр или знаков . _ -</p>}
            <label htmlFor="profile-password">Пароль</label>
            <input id="profile-password" name="password" type="password"
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              minLength={mode === "register" ? 15 : 1} maxLength={128} required />
            {mode === "register" && <>
              <p className="hint">Не меньше 15 символов.</p>
              <label htmlFor="profile-confirmation">Повторите пароль</label>
              <input id="profile-confirmation" name="confirmation" type="password" autoComplete="new-password"
                minLength={15} maxLength={128} required />
            </>}
            <button type="submit" className="primary">{busy ? "Подождите…" : mode === "login" ? "Войти" : "Создать аккаунт"}</button>
          </fieldset>
        </form>
        <button type="button" className="link" disabled={busy} onClick={() => {
          setMode(mode === "login" ? "register" : "login");
          setError("");
        }}>{mode === "login" ? "Зарегистрироваться" : "У меня уже есть аккаунт"}</button>
      </>}
      {error && <p className="error" role="alert">{error}</p>}
    </dialog>
  </>;
}
