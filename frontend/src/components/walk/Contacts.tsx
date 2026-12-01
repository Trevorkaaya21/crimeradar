// "My people": the friends and family CrimeRadar tells when you need help. Saved on this phone only.

import { useState, type FormEvent } from 'react';
import { useApp } from '../../context';
import { MAX_CONTACTS, newId, type Contact } from '../../lib/storage';
import { cleanPhone, validPhone } from '../../lib/walk';
import { Icon } from '../ui';

export default function Contacts({ contacts, onChange }: { contacts: Contact[]; onChange: (list: Contact[]) => void }) {
  const { toast } = useApp();
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [error, setError] = useState<string | null>(null);
  const full = contacts.length >= MAX_CONTACTS;

  const add = (e: FormEvent) => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) { setError('Type a name, like Mom.'); return; }
    if (!validPhone(phone)) { setError('Type a phone number with 7 to 15 numbers.'); return; }
    onChange([...contacts, { id: newId(), name: trimmed.slice(0, 40), phone: cleanPhone(phone) }]);
    setName('');
    setPhone('');
    setError(null);
  };

  const remove = (c: Contact) => {
    onChange(contacts.filter((x) => x.id !== c.id));
    toast(`Removed ${c.name}.`, { actionLabel: 'Undo', onAction: () => onChange(contacts) });
  };

  return (
    <div className="ez-people">
      <ul className="place-list">
        {!contacts.length && <li style={{ display: 'block' }}><span className="hint">No one yet. Add a person you trust, like Mom or a best friend.</span></li>}
        {contacts.map((c) => (
          <li key={c.id}>
            <span className="s-icon"><Icon name="user" className="icon-sm" /></span>
            <span style={{ minWidth: 0 }}><div className="p-name">{c.name}</div><div className="p-addr">{c.phone}</div></span>
            <button className="icon-btn" type="button" aria-label={`Remove ${c.name}`} onClick={() => remove(c)}><Icon name="trash" className="icon-sm" /></button>
          </li>
        ))}
      </ul>
      {full
        ? <p className="hint">You can add up to {MAX_CONTACTS} people.</p>
        : (
          <form className="ez-add" onSubmit={add} noValidate>
            <input className="input" aria-label="Name" placeholder="Name (like Mom)" maxLength={40} value={name} autoComplete="off"
              aria-invalid={error ? true : undefined} onChange={(e) => setName(e.target.value)} />
            <input className="input" aria-label="Phone number" placeholder="Phone number" inputMode="tel" maxLength={20} value={phone} autoComplete="off"
              aria-invalid={error ? true : undefined} onChange={(e) => setPhone(e.target.value)} />
            <button className="btn btn-secondary" type="submit"><Icon name="plus" className="icon-sm" />Add</button>
          </form>
        )}
      {error && <p className="form-error" role="alert">{error}</p>}
      <p className="hint">Saved on this phone only. CrimeRadar never uploads your people.</p>
    </div>
  );
}
