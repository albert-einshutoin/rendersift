import { StrictMode, useEffect, useReducer } from 'react';
import { createRoot } from 'react-dom/client';
import { Shell, useMarkReady } from './common.jsx';

const STEPS = ['Account', 'Workspace', 'Plan', 'Confirm'];
const initial = { step: 1, values: { email: 'kana@example', name: 'Kana', workspace: '', region: 'tokyo', seats: 3 }, touched: false };

function validate(v) {
  const errors = {};
  if (!/^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i.test(v.email)) errors.email = 'Enter a valid email address.';
  if (v.workspace.trim().length < 3) errors.workspace = 'Workspace name needs at least 3 characters.';
  if (v.seats < 1 || v.seats > 50) errors.seats = 'Seats must be between 1 and 50.';
  return errors;
}

function reducer(state, action) {
  switch (action.type) {
    case 'set': return { ...state, values: { ...state.values, [action.key]: action.value } };
    case 'submit': return { ...state, touched: true };
    default: return state;
  }
}

function Wizard() {
  const [state, dispatch] = useReducer(reducer, initial);
  const errors = state.touched ? validate(state.values) : {};
  // Simulate the user pressing "Continue" with an invalid form, then signal ready.
  useEffect(() => { dispatch({ type: 'submit' }); }, []);
  useMarkReady(state.touched);
  const field = (key, label, props = {}) => (
    <label className={`field${errors[key] ? ' invalid' : ''}`}>
      <span>{label}</span>
      <input value={state.values[key]} onChange={(e) => dispatch({ type: 'set', key, value: e.target.value })} aria-invalid={Boolean(errors[key])} {...props} />
      {errors[key] && <span className="err" role="alert">{errors[key]}</span>}
    </label>
  );
  return (
    <>
      <h1>Create your workspace</h1>
      <ol className="steps">{STEPS.map((s, i) => <li key={s} className={i < state.step ? 'done' : i === state.step ? 'cur' : ''}>{i + 1}<span>. {s}</span></li>)}</ol>
      <form onSubmit={(e) => { e.preventDefault(); dispatch({ type: 'submit' }); }}>
        {field('email', 'Billing email', { type: 'email' })}
        {field('workspace', 'Workspace name', { placeholder: 'acme-design' })}
        <label className="field"><span>Data region</span>
          <select value={state.values.region} onChange={(e) => dispatch({ type: 'set', key: 'region', value: e.target.value })}>
            <option value="tokyo">Tokyo (ap-northeast-1)</option><option value="frankfurt">Frankfurt (eu-central-1)</option><option value="virginia">Virginia (us-east-1)</option>
          </select></label>
        {field('seats', 'Seats', { type: 'number', min: 1, max: 50 })}
        <p className="muted">{Object.keys(errors).length} problem(s) to fix before continuing.</p>
        <button className="btn ghost" type="button">Back</button> <button className="btn" type="submit">Continue</button>
      </form>
    </>
  );
}

createRoot(document.getElementById('root')).render(<StrictMode><Shell active="Signup"><Wizard /></Shell></StrictMode>);
