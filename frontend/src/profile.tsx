import { Icon } from "./icon";
import { useState } from "react";
import type { FormEvent } from "react";

import { date, useAccount, type User } from "./account";
type AuthResponse = { user: User | null };
export function Profile() {
  const {dialog, user, changeUser, loading, request, refresh, login} = useAccount();
  const [saved, setSaved] = useState(false);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    setSaved(false);
    const password = form.get("password");
    const expected = user ? form.get("new_password") : password;
    if ((user || mode === "register") && expected !== form.get("confirmation")) {
      setError("Пароли не совпадают.");
      return;
    }
    setError("");
    setBusy(true);
    try {
      if (user && !form.get("new_password")) {
        form.delete("new_password");
        form.delete("confirmation");
      }
      const { user: signedIn } = await request<AuthResponse>(user ? "profile" : mode,
        user ? "PATCH" : "POST", Object.fromEntries(form.entries()));
      changeUser(signedIn);
      if (user) { element.reset(); setSaved(true); }
      else { dialog.current?.close(); await refresh(signedIn?.id); }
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
      await request("logout", "POST");
      changeUser(null);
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
      onClick={login}>
      <Icon name="user" />{user ? "Профиль" : "Войти"}
    </button>
    <dialog ref={dialog} className="profile-dialog" aria-labelledby="profile-title"
      onClose={() => { dialog.current?.querySelector("form")?.reset(); setError(""); setSaved(false); setMode("login"); }}
      onCancel={event => { if (busy) event.preventDefault(); }}>
      <div className="heading">
        <h2 id="profile-title">{user ? "Профиль" : mode === "login" ? "Вход" : "Регистрация"}</h2>
        <button type="button" className="link" disabled={busy} onClick={() => dialog.current?.close()}>Закрыть</button>
      </div>
      {user ? <div className="profile-account">
        <dl><dt>{user.email ? "Email" : "Логин"}</dt><dd>{user.login}</dd>
          <dt>Дата регистрации</dt><dd>{user.created ? date(user.created) : "Нет данных"}</dd></dl>
        <form className="profile-form" key={user.username} onSubmit={submit}>
          <fieldset disabled={busy}>
            <label htmlFor="display-name">Имя</label>
            <input id="display-name" name="username" required minLength={2} maxLength={48} defaultValue={user.username} />
            <label htmlFor="current-password">Текущий пароль для подтверждения</label>
            <input id="current-password" type="password" name="password" required autoComplete="current-password" maxLength={128} />
            <label htmlFor="new-password">Новый пароль · необязательно</label>
            <input id="new-password" type="password" name="new_password" autoComplete="new-password" minLength={15} maxLength={128} />
            <label htmlFor="repeat-password">Повторите новый пароль</label>
            <input id="repeat-password" type="password" name="confirmation" autoComplete="new-password" minLength={15} maxLength={128} />
            <p className="hint">Не менее 15 символов. Смена пароля завершит остальные сеансы.</p>
            <button type="submit" className="primary">Сохранить изменения</button>
            {saved && <p role="status">Изменения сохранены.</p>}
          </fieldset>
        </form>
        <button type="button" className="primary" disabled={busy} onClick={signOut}>
          {busy ? "Выходим…" : "Выйти"}
        </button>
      </div> : <>
        <p className="hint">Карта и рейтинг доступны без аккаунта.</p>
        <form className="profile-form" key={mode} onSubmit={submit}>
          <fieldset disabled={busy}>
            <label htmlFor="profile-username">{mode === "register" ? "Имя" : "Email или прежний логин"}</label>
            <input id="profile-username" name="username" autoComplete={mode === "register" ? "name" : "username"}
              autoCapitalize="none" spellCheck={false} minLength={2} maxLength={mode === "register" ? 48 : 254} required />
            {mode === "register" && <>
              <label htmlFor="profile-email">Email</label>
              <input id="profile-email" name="email" type="email" autoComplete="email" required maxLength={254} />
            </>}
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
