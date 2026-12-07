// The Settings page: how often prices are fetched, and the keys of the sources.
// A key goes to the API once and never comes back: the page only ever learns that a
// key is set and, for long keys, its last characters.
import { type FormEvent, useId, useRef, useState } from "react";
import type { PriceRefresh, Secret } from "../api/client";
import {
  useMeta,
  useRemoveSecret,
  useSaveSecret,
  useSaveSettings,
  useSecrets,
  useSettings,
} from "../api/hooks";

const REFRESHES: readonly { value: PriceRefresh; label: string }[] = [
  { value: "daily", label: "Once a day" },
  { value: "60min", label: "60 min" },
  { value: "15min", label: "15 min" },
];

function PriceRefreshCard({ readOnly }: { readOnly: boolean }) {
  const settings = useSettings();
  const save = useSaveSettings();
  const labelId = useId();
  const current = settings.data?.price_refresh;
  return (
    <section className="card">
      <h2>Price refresh</h2>
      <div className="field">
        <div id={labelId} className="field-label">
          Price refresh interval
        </div>
        <fieldset className="button-row choices" aria-labelledby={labelId}>
          {REFRESHES.map((choice) => (
            <button
              key={choice.value}
              type="button"
              className="btn"
              aria-pressed={choice.value === current}
              disabled={readOnly || !settings.data || save.isPending}
              onClick={() => save.mutate({ price_refresh: choice.value })}
            >
              {choice.label}
            </button>
          ))}
        </fieldset>
        {save.isError ? <div className="error">{save.error.message}</div> : null}
      </div>
    </section>
  );
}

function keyText(secret: Secret): string {
  if (!secret.is_set) return "Not set";
  return secret.ending ? `•••• ${secret.ending}` : "••••";
}

function Keys({ readOnly }: { readOnly: boolean }) {
  const secrets = useSecrets();
  const save = useSaveSecret();
  const remove = useRemoveSecret();
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const selectId = useId();
  const inputId = useId();

  const list = secrets.data ?? [];
  const chosen = list.find((s) => s.name === name) ?? list[0];
  const title = (s: Secret) => `${s.source_name} · ${s.label}`;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!chosen || !value.trim()) return;
    setNote("");
    save.mutate(
      { name: chosen.name, value },
      {
        onSuccess: (saved) => {
          setValue("");
          setNote(`Saved: ${title(saved)}${saved.ending ? `, ends in ${saved.ending}` : ""}.`);
        },
      },
    );
  };

  const replace = (secret: Secret) => {
    setName(secret.name);
    setNote("");
    input.current?.focus();
  };

  const removeKey = (secret: Secret) => {
    if (!window.confirm(`Remove ${title(secret)}?`)) return;
    setNote("");
    remove.mutate(secret.name, { onSuccess: () => setNote(`Removed: ${title(secret)}.`) });
  };

  const failure = save.error ?? remove.error ?? secrets.error;
  return (
    <section className="card table-card">
      <h2>Connections and keys</h2>
      <div className="scroll-x">
        <div className="table keys">
          <div className="head">
            <span>Source</span>
            <span>Key</span>
            <span>Status</span>
            <span />
          </div>
          {list.map((secret) => (
            <div className="row" key={secret.name}>
              <span>
                <span className="name">{secret.source_name}</span>
                <span className="use">{secret.label}</span>
              </span>
              <span className={secret.is_set ? "key" : "key muted"}>{keyText(secret)}</span>
              <span className="with-dot">
                <span className={`dot ${secret.is_set ? "ok" : ""}`} />
                {secret.is_set ? "Saved" : "Missing"}
              </span>
              <span className="actions">
                {secret.is_set ? (
                  <>
                    <button
                      type="button"
                      className="btn plain"
                      disabled={readOnly}
                      onClick={() => replace(secret)}
                      aria-label={`Replace ${title(secret)}`}
                    >
                      Replace
                    </button>
                    <button
                      type="button"
                      className="btn plain"
                      disabled={readOnly || remove.isPending}
                      onClick={() => removeKey(secret)}
                      aria-label={`Remove ${title(secret)}`}
                    >
                      Remove
                    </button>
                  </>
                ) : null}
              </span>
            </div>
          ))}
        </div>
      </div>
      <form className="key-form" onSubmit={submit} autoComplete="off">
        <div className="field which">
          <label htmlFor={selectId}>Key for</label>
          <select
            id={selectId}
            value={chosen?.name ?? ""}
            disabled={readOnly}
            onChange={(event) => setName(event.target.value)}
          >
            {list.map((secret) => (
              <option key={secret.name} value={secret.name}>
                {title(secret)}
              </option>
            ))}
          </select>
        </div>
        <div className="field value">
          <label htmlFor={inputId}>Paste the key</label>
          <input
            id={inputId}
            ref={input}
            type="password"
            autoComplete="off"
            spellCheck={false}
            placeholder="Hidden once saved"
            value={value}
            disabled={readOnly}
            onChange={(event) => setValue(event.target.value)}
          />
        </div>
        <button
          type="submit"
          className="btn primary"
          disabled={readOnly || !chosen || !value.trim() || save.isPending}
        >
          Save
        </button>
      </form>
      <output className={failure ? "form-note error" : "form-note"}>
        {failure ? failure.message : note}
      </output>
    </section>
  );
}

export function Settings() {
  const meta = useMeta();
  // sample data cannot be changed; until the mode is known nothing can be sent either
  const readOnly = meta.data?.demo !== false;
  return (
    <>
      <div className="page-head">
        <h1>Settings</h1>
      </div>
      <PriceRefreshCard readOnly={readOnly} />
      <Keys readOnly={readOnly} />
    </>
  );
}
